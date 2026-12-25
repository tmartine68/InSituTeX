"""Compare each editable cell of an inserted table with its printed rules."""
import unittest

import pymupdf

from cells import ruled_cells
from equations import units
from project import render_project


class InsertedTables(unittest.TestCase):
    def test_no_expansion_with_missing_displaced_or_shared_edges(self):
        grid = [('stroke-path',box) for box in [(0,0,100,1),(0,20,100,21),
                                                (0,.5,1,20.5),(99,.5,100,20.5)]]
        pairs = [(1,0,1,(5,12),(5,12))]
        self.assertEqual(ruled_cells(pairs,grid,grid),{1:(.5,.5,99.5,20.5)})
        self.assertFalse(ruled_cells(pairs,grid,grid[:-1]))
        shifted = [('stroke-path',(x+1,y,r+1,b)) for _,(x,y,r,b) in grid]
        self.assertFalse(ruled_cells(pairs,grid,shifted))
        pairs.append((2,2,3,(55,12),(55,12)))
        self.assertFalse(ruled_cells(pairs,grid,grid))

    def check_grid(self,rows,styled=False):
        cols = len(rows[0])
        root = r'\documentclass{article}'+'\n'
        if styled:
            root += (r'\newenvironment{PageTeXBody}{\par\vspace{0pt}\rmfamily'
                     r'\fontsize{10pt}{12pt}\selectfont}{\par\vspace{0pt}}% Body'+'\n')
        root += '\\begin{document}\n'
        name = 'part.tex' if styled else 'main.tex'
        nl = '\r\n' if styled else '\n'
        source = ('\\begin{PageTeXBody}'+nl if styled else root)+'% 🧪'+nl
        source += nl.join([
            'Measured values',r'\begin{table}[htbp]',r'\centering',
            r'\caption{Summary.}\label{tab:summary}',r'\smallskip',
            r'\renewcommand{\arraystretch}{1.3}',
            r'\begin{tabular}{|*{%d}{p{\dimexpr(\linewidth-%d\tabcolsep-%d\arrayrulewidth)/%d\relax}|}}'
            %(cols,2*cols,cols+1,cols),r'\hline',''])
        expected = {}
        for r,row in enumerate(rows,1):
            for c,value in enumerate(row,1):
                start = units(source) + (0 if value else 1)
                expected[r,c] = (start,start+units(value))
                source += value + (' & ' if c<cols else r' \\ \hline'+nl)
        source += nl.join([r'\end{tabular}',r'\end{table}','remain unchanged.',
                           r'\end{PageTeXBody}' if styled else r'\end{document}',''])
        files = {name:source}
        if styled:
            files['main.tex'] = root+'\\input{part}\n\\end{document}\n'
        project = dict(root='main.tex',active=name,files=files)
        page, = render_project(project,source)['pages']
        cells = {(b[8],b[9]):b for b in page['cells']}
        self.assertEqual(len(page['cells']),len(expected))
        self.assertEqual(set(cells),set(expected))
        self.assertEqual({(b[0],b[6],b[7]) for b in page['captions']},
                         {(units(source[:source.index('Summary.')]),name,'table')})
        body = {b[0] for b in page['hits'] if b[5]==name and b[6]}
        for word in ('values','remain'):
            at = units(source[:source.index(word)])
            self.assertTrue(set(range(at,at+len(word)))<=body,word)

        # The independently exported PDF has exactly one ruled grid.
        with pymupdf.open(stream=render_project(project,source,pdf=True)) as clean:
            lines = [(a,b) for path in clean[0].get_drawings()
                     for kind,a,b in path['items'] if kind=='l']
        xs = sorted({a.x for a,b in lines if a.x==b.x})
        ys = sorted({a.y for a,b in lines if a.y==b.y})
        self.assertEqual((len(xs),len(ys)),(cols+1,len(rows)+1))
        for (r,c),box in cells.items():
            self.assertEqual((box[0],box[5]),expected[r,c])
            self.assertEqual(box[6:8],[name,1])
            for actual,edge in zip(box[1:5],(xs[c-1],ys[r-1],xs[c],ys[r])):
                self.assertAlmostEqual(actual,edge,delta=1,msg=f'row {r}, column {c}')
        return ys

    def test_single_blank_cell(self):
        self.check_grid([['']])

    def test_empty_grid(self):
        self.check_grid([['','',''],['','','']])

    def test_wrapping_expands_the_whole_row_in_an_included_paragraph(self):
        text = 'The measured values in this column wrap onto several lines of text.'
        ys = self.check_grid([['','',''],['',text,'']],styled=True)
        self.assertGreater(ys[2]-ys[1],2*(ys[1]-ys[0]))
