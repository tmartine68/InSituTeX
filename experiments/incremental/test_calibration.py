"""Check checkpoint admission separately from exact client-side map reuse."""
from copy import deepcopy
import gc
from hashlib import sha256
import json
import unittest
from weakref import ref

from checkpoint import Session
from project import TARGETS, calibrate, omit_unchanged_maps, restore_calibration, same_layout


def digest(page):
    fields = [page[key] for key in ('width', 'height', *TARGETS)]
    return sha256(json.dumps(fields, separators=(',', ':')).encode()).hexdigest()


class Calibration(unittest.TestCase):
    def setUp(self):
        self.session = Session()
        self.addCleanup(self.session.close)
        child = 'chapters/a.tex'
        self.stock = dict(
            width=612, height=792, pixels='a'*64,
            hits=[[10, 74.34, 80, 80.02, 90, child, 1, 12],
                  [12, 80.02, 80, 86.52, 90, child, 1]],
            equations=[[15, 110, 80, 127, 90, 19, child]],
            references=[[86, 160, 80, 166, 90, 94, child, 'eq:a', [[0,110,80,127,90]], 'equation']],
            bibliography=[['example',74,550,430,575]],
            search=[['fiX', 80, 90, [74.3, 80, 74.3, 80, 80, 86.5]]],
            citations=[[20, 130, 80, 140, 90, 28, child]],
            captions=[[38, 109, 100, 150, 114, 45, child, 'figure']],
            cells=[[50, 100, 120, 150, 134, 57, child, 2, 0, 1]],
            figures=[[68, 100, 145, 220, 180, 71, child, 'images/a.pdf']],
            comments=[[80, 220, 80, 250, 106, 84, child, 74, 85]])
        self.stock['mapping'] = digest(self.stock)

    def rounded(self):
        page = deepcopy(self.stock)
        page['hits'][0][1] += .02
        page['hits'][0][3] -= .01
        page['equations'][0][1] += 1/65536
        page['equations'][0][3] -= 1/65536
        page['search'][0][3][-1] += .1
        page['mapping'] = digest(page)
        return page

    def test_exact_pixels_and_page_dimensions_are_mandatory(self):
        self.assertTrue(same_layout(self.stock, deepcopy(self.stock)))
        self.assertFalse(same_layout(self.stock, dict(self.stock, pixels='b'*64)))
        for key in ('width', 'height'):
            with self.subTest(key=key):
                page = self.rounded()
                page[key] += .001
                page['mapping'] = digest(page)
                self.assertFalse(same_layout(self.stock, page))

    def test_only_tiny_horizontal_differences_are_admitted(self):
        page = self.rounded()
        self.assertNotEqual(self.stock['mapping'], page['mapping'])
        self.assertTrue(same_layout(self.stock, page))
        self.assertTrue(same_layout(page, self.stock))
        for key, delta in [('hits', .03), ('equations', 2/65536)]:
            for edge in (1, 3):
                with self.subTest(key=key, edge=edge):
                    page = deepcopy(self.stock)
                    page[key][0][edge] += delta
                    page['mapping'] = digest(page)
                    self.assertFalse(same_layout(self.stock, page))
        for edges in ([74.5, 80, 74.3, 80, 80, 86.5], [74.3, 80]):
            page = deepcopy(self.stock)
            page['search'][0][3] = edges
            page['mapping'] = digest(page)
            self.assertFalse(same_layout(self.stock, page))

    def test_source_edges_rows_and_object_metadata_stay_exact(self):
        # Include complete ligature endpoints and the same basename in a
        # different directory. Equal ink cannot establish source identity.
        for key, fields in (
                ('hits', {0:11, 2:80.01, 4:90.01, 5:'appendix/a.tex', 6:0, 7:13}),
                ('equations', {0:16, 2:80.001, 4:90.001, 5:20, 6:'appendix/a.tex'}),
                ('search', {0:'fiY', 1:80.1, 2:90.1}),
                ('citations', {1:130.01, 5:29}),
                ('references', {7:'eq:b', 8:[[1,110,80,127,90]], 9:'table'}),
                ('bibliography', {0:'other', 3:400}),
                ('captions', {1:109.01, 7:'table'}),
                ('cells', {1:100.01, 8:1}),
                ('figures', {1:100.01, 7:'images/b.pdf'}),
                ('comments', {1:220.01, 7:75})):
            for field, value in fields.items():
                with self.subTest(key=key, field=field):
                    page = self.rounded()
                    page[key][0][field] = value
                    page['mapping'] = digest(page)
                    self.assertFalse(same_layout(self.stock, page))
        for key in TARGETS:
            with self.subTest(missing=key):
                page = self.rounded()
                page[key].pop()
                page['mapping'] = digest(page)
                self.assertFalse(same_layout(self.stock, page))

    def test_transmission_still_requires_an_exact_mapping_digest(self):
        page = self.rounded()
        self.assertTrue(same_layout(self.stock, page))
        before = deepcopy(page)
        omit_unchanged_maps([page], [self.stock])
        self.assertEqual(page, before)
        # A new image can independently share an already transmitted map.
        page.update(pixels='b'*64, image='new image')
        omit_unchanged_maps([page], [before])
        self.assertTrue(set(TARGETS).isdisjoint(page))
        self.assertEqual(page['mapping'], before['mapping'])
        self.assertEqual(page['image'], 'new image')

    def test_cached_stock_map_survives_transmission_without_holding_images(self):
        class Image(str):
            pass
        stock = dict(self.stock, image=Image('original PNG'))
        candidate = dict(self.rounded(), image=Image('candidate PNG'))
        pictures = ref(stock['image']), ref(candidate['image'])
        calibrate([stock], [candidate], self.session)
        omit_unchanged_maps([stock], [self.stock])
        del stock, candidate
        gc.collect()
        self.assertTrue(all(picture() is None for picture in pictures))
        for image in ({}, {'image':'fresh PNG'}):
            page = dict(self.rounded(), **image)
            restore_calibration([page], self.session)
            self.assertEqual(page, {**self.stock, **image})
            self.assertEqual(digest(page), page['mapping'])
            omit_unchanged_maps([page], [self.stock])
            self.assertTrue(set(TARGETS).isdisjoint(page))

    def test_equal_numbers_with_different_serializations_restore_exact_digest(self):
        # JSON preserves the sign of zero, unlike Python's list equality.
        stock = deepcopy(self.stock)
        stock['hits'][0][1] = 0.0
        stock['mapping'] = digest(stock)
        candidate = deepcopy(stock)
        candidate['hits'][0][1] = -0.0
        candidate['mapping'] = digest(candidate)
        self.assertNotEqual(stock['mapping'], candidate['mapping'])
        calibrate([stock], [candidate], self.session)
        restore_calibration([candidate], self.session)
        self.assertEqual(candidate['mapping'], stock['mapping'])
        self.assertEqual(digest(candidate), candidate['mapping'])

    def test_cache_invalidated_by_page_number_pixels_or_any_map_change(self):
        calibrate([self.stock], [self.rounded()], self.session)
        different_source = self.rounded()
        different_source['hits'][0][0] += 1
        different_source['mapping'] = digest(different_source)
        different_rounding = self.rounded()
        different_rounding['hits'][0][1] -= .01
        different_rounding['mapping'] = digest(different_rounding)
        self.assertTrue(same_layout(self.stock, different_rounding))
        for case, pages in (
                ('number', [deepcopy(self.stock), self.rounded()]),
                ('pixels', [dict(self.rounded(), pixels='c'*64)]),
                ('source', [different_source]),
                ('rounding', [different_rounding])):
            with self.subTest(case=case):
                before = deepcopy(pages)
                restore_calibration(pages, self.session)
                self.assertEqual(pages, before)

    def test_reset_and_rejected_sessions_cannot_contribute_cached_maps(self):
        for mode in ('close', 'restart', 'count', 'mismatch'):
            with self.subTest(mode=mode):
                self.session.begin('main.tex', {})
                calibrate([self.stock], [self.rounded()], self.session)
                self.assertTrue(self.session.calibration)
                if mode == 'close':
                    self.session.close()
                elif mode == 'restart':
                    self.session.begin('other.tex', {})
                else:
                    pages = [self.rounded()]
                    if mode == 'mismatch':
                        pages.append(dict(self.rounded(), pixels='c'*64))
                    calibrate([self.stock, self.stock], pages, self.session)
                    self.assertIsNone(self.session.tmp)
                self.assertFalse(self.session.calibration)
                candidate = self.rounded()
                restore_calibration([candidate], self.session)
                self.assertEqual(candidate, self.rounded())
