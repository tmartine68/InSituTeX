"""Saving one revision while rendering it on the independent preview pipe."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from checkpoint import ENGINE, Session
from page_cache import Revision
from project import pack_shifts
from project_paths import UnsafeProject
from project_store import Store, StaleVersion
from project_worker import request

ROOT, FILE = 'main.tex','chapters/a.tex'
FILES = {ROOT:b'\\input{chapters/a}',FILE:b'Initial.','other.dat':b'non-text asset'}


class PairedEdit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name)/'copies')
        self.pid = self.store.create(FILES,ROOT,trusted=True).project_id
        self.text = 'Revised 🔬.\r\n'
        self.edit = dict(active=FILE,changes={FILE:self.text},version=1,additions=[])

    def render(self, **updates):
        fields = dict(self.edit,op='render',pairedSave=True,shiftMaps=True,
                      revision=2,visible=[ROOT,FILE])
        return request(self.store,self.pid,{**fields,**updates})

    def save(self):
        return request(self.store,self.pid,dict(self.edit,op='save',draft=None))

    def check_proof(self, page, saved):
        self.assertEqual(page['pairedSave'],dict(version=saved['version'],manifest=saved['manifest']))
        self.assertEqual(saved['manifest'],self.store.read(self.pid).manifest)

    def check_inputs(self, project, source, **unused):
        self.assertEqual(project['files'][FILE],self.text)
        self.assertEqual(source,self.text)
        self.assertTrue(project['shiftMaps'])
        return {}

    def test_render_then_save(self):
        with patch('project.render_project',self.check_inputs):
            page = self.render()
        self.assertEqual(self.store.read(self.pid).version,1)
        self.check_proof(page,self.save())

    def test_save_then_render(self):
        saved = self.save()
        with patch('project.render_project',self.check_inputs):
            self.check_proof(self.render(),saved)

    def test_save_during_render(self):
        receipts = []
        def overlap(*args,**kwargs):
            receipts.append(self.save())
            return self.check_inputs(*args,**kwargs)
        with patch('project.render_project',overlap):
            self.check_proof(self.render(),receipts[0])

    def test_wrong_source_or_hidden_asset_rejects_saved_head(self):
        saved = self.save()
        with patch('project.render_project') as renderer:
            with self.assertRaises(StaleVersion):
                self.render(changes={FILE:'Different.'})
            self.store.save(self.pid,saved['version'],{FILE:b'Next.', 'other.dat':b'changed'},
                            active=FILE,draft=None)
            with self.assertRaises(StaleVersion):
                self.render(version=2,changes={FILE:'Next.'})
            renderer.assert_not_called()

    def test_later_change_or_trust_loss_during_render(self):
        def overlap(*args,**kwargs):
            self.save()
            self.store.save(self.pid,2,{FILE:b'Later.'},active=FILE,draft=None)
            return {}
        with patch('project.render_project',overlap), self.assertRaises(StaleVersion):
            self.render()
        self.store.save(self.pid,3,{FILE:b'Unreviewed.'},active=FILE,draft=None,external=True)
        with patch('project.render_project') as renderer, self.assertRaises(UnsafeProject):
            self.render(version=3,changes={FILE:'Unreviewed.'})
        renderer.assert_not_called()

    def test_pair_rejects_nonlocal_edits(self):
        for changes in ({}, {FILE:'Initial.'}, {FILE:'Different.',ROOT:'Changed.'}):
            with self.subTest(changes=changes), self.assertRaises(StaleVersion):
                self.render(changes=changes)
        self.store.save(self.pid,1,{},active=FILE,draft='An uncommitted draft')
        with self.assertRaises(UnsafeProject):
            self.render(version=2)

    @unittest.skipUnless(ENGINE.is_file(), 'requires checkpoint engine')
    def test_real_paired_page_matches_independent_render_after_offset_shift(self):
        session = Session()
        self.addCleanup(session.close)
        root = b'\\documentclass{article}\n\\begin{document}\n\\input{chapters/a}\n\\end{document}\n'
        chapter = 'First words.\n\\newpage\nA fine office at 15\\%.\n'
        self.pid = self.store.create({ROOT:root, FILE:chapter.encode()},ROOT,trusted=True).project_id
        params = dict(op='render',version=1,revision=1,active=FILE,visible=[ROOT,FILE],
                      changes={},shiftMaps=True)
        before = request(self.store,self.pid,params,session=session)['pages']
        previous = [dict(pixels=p['pixels'],mapping=p['mapping']) for p in before]
        self.edit['changes'][FILE] = chapter.replace('First words','First  words')
        saved = self.save()
        page = request(self.store,self.pid,dict(params,**self.edit,revision=2,
                       previous=previous,pairedSave=True),session=session)
        self.check_proof(page,saved)
        reference = request(self.store,self.pid,dict(params,version=2,revision=2))
        shifted = page['pages'][1]
        self.assertEqual(shifted['shift'],dict(base=before[1]['mapping'],file=FILE,delta=1))
        self.assertEqual(shifted['mapping'],reference['pages'][1]['mapping'])
        self.assertEqual(shifted['pixels'],reference['pages'][1]['pixels'])
        for a,b in zip(before[1]['hits'],reference['pages'][1]['hits'],strict=True):
            self.assertEqual(a[0]+1,b[0])
            self.assertEqual(a[1:7],b[1:7])
            if len(a)==8:
                self.assertEqual(a[7]+1,b[7])


class ShiftedMaps(unittest.TestCase):
    def setUp(self):
        self.old = dict(pixels='image',mapping='before')
        self.hits = [[8,1,2,3,4,FILE,1],[9,5,6,7,8,FILE,1,12]]
        self.base = [('before','image',[['text']],self.hits)]
        self.new = dict(self.old,mapping='after',comments=[[26]],search=[['text']],
                        hits=[[6,1,2,3,4,FILE,1],[7,5,6,7,8,FILE,1,10]])

    def test_reconstruct_atomic_range_and_keep_fresh_objects(self):
        revision = Revision()
        self.assertEqual(pack_shifts([self.new],[self.old],self.base,revision),1)
        self.assertEqual(self.new['shift'],dict(file=FILE,delta=-2,base='before'))
        self.assertEqual(self.new['comments'],[[26]])
        self.assertFalse({'hits','search'} & self.new.keys())
        self.assertEqual(revision.shift_base[0][-1][1][-1],10)
        self.assertEqual(self.hits[1][-1],12)

    def test_stale_or_nonuniform_maps_use_complete_payload(self):
        for key,value in [('mapping','older'),('pixels','older')]:
            self.assertEqual(pack_shifts([self.new],[dict(self.old,**{key:value})],
                                         self.base,Revision()),0)
        for index,value in [(0,8),(1,6),(5,ROOT),(6,0),(7,11)]:
            page = deepcopy(self.new)
            page['hits'][1][index] = value
            self.assertEqual(pack_shifts([page],[self.old],self.base,Revision()),0)
            self.assertIn('hits',page)
        self.new['search'] = []
        self.assertEqual(pack_shifts([self.new],[self.old],self.base,Revision()),0)
