import unittest
from wj_learning_projection import project_images

class LearningProjectionTests(unittest.TestCase):
    def setUp(self):
        self.sha='a'*64
        self.files={'images/figure.png':{'id':'F1','sha256':self.sha,'size':12}}
        self.catalog={'F1':(self.sha,12,self.sha+'.png')}

    def project(self,body,files=None,catalog=None):
        return project_images(body,self.files if files is None else files,
                              self.catalog if catalog is None else catalog)

    def test_repeated_images_stay_in_original_order(self):
        line='![图](images/figure.png)'
        body='第一段\n'+line+'\n第二段\n'+line+'\n'
        expected=body.replace('images/figure.png','attachments/'+self.sha+'.png')
        self.assertEqual(self.project(body),expected)

    def test_removed_and_remote_images_are_not_resolved(self):
        for line in ('![图](images/figure.png)','![remote](https://example.invalid/x.png)',
                     '![bad](../secret.png)'):
            result=self.project(line,catalog={})
            self.assertNotIn('![' ,result)
            self.assertNotIn('https:',result)
            self.assertNotIn('../',result)

    def test_mismatched_hash_size_or_filename_is_rejected(self):
        for actual in (('b'*64,12,'b'*64+'.png'),(self.sha,13,self.sha+'.png'),
                       (self.sha,12,'../secret.png'),(self.sha,12,self.sha+'.docx')):
            with self.subTest(actual=actual),self.assertRaises(ValueError):
                self.project('![图](images/figure.png)',catalog={'F1':actual})

    def test_non_image_content_and_line_endings_preserved(self):
        text='# Heading\r\n正文 | table\r\n\r\n'
        self.assertEqual(self.project(text),text)
        self.assertTrue(self.project('![图](images/figure.png)\r\n').endswith('\r\n'))

    def test_alt_text_escaped(self):
        result=self.project('![A*B](images/figure.png)')
        self.assertIn(r'A\*B',result)

if __name__=='__main__':unittest.main()
