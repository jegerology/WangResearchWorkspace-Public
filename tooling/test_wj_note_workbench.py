import io
import unittest
from zipfile import ZipFile
from xml.etree import ElementTree as ET
from wj_note_workbench import word_bytes,get_note,W

class Tests(unittest.TestCase):
    def test_word_editable(self):
        raw=word_bytes({'title':'科研 & test','body':'## 方法\n蛋白 42 µM\n<script>','source':'DOI'})
        self.assertEqual(raw,word_bytes({'title':'科研 & test','body':'## 方法\n蛋白 42 µM\n<script>','source':'DOI'}))
        with ZipFile(io.BytesIO(raw)) as z:
            self.assertEqual(set(z.namelist()),{'[Content_Types].xml','_rels/.rels','word/document.xml'})
            root=ET.fromstring(z.read('word/document.xml'))
            self.assertEqual([p.text for p in root.iter('{'+W+'}t')],['科研 & test','方法','蛋白 42 µM','<script>','来源：DOI'])
        from docx import Document
        self.assertEqual(Document(io.BytesIO(raw)).paragraphs[2].text,'蛋白 42 µM')
    def test_exact_revision(self):
        class Store:
            def get_note(self,i): return {'version':2} if i=='a' else None
        self.assertEqual(get_note(Store(),{'id':'a','version':2})['version'],2)
        for req in [{'id':'a','version':1},{'id':'b','version':2},{'id':'a','version':True}]:
            with self.assertRaises(ValueError): get_note(Store(),req)
