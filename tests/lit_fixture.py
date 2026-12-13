"""Fresh artificial PDF fixture; contains no real article or research data."""
from pathlib import Path
import sys

LABEL='Illustrative local reading workflow'
PAGE_ONE=[
    'SYNTHETIC READING SAMPLE',
    'Illustrative local reading workflow',
    '',
    'A text layer permits reading without sending the file outside the workstation.',
    'This fabricated paragraph mentions an active site and a negative control.',
    'A confidence interval is a term in the offline glossary.',
    'The same active site phrase appears a second time to test exact anchors.',
    '',
    'These sentences do not describe a real dataset or an experimental result.',
]
PAGE_TWO=[
    'SYNTHETIC SAMPLE - PAGE 2',
    '',
    'A fabricated result section checks page locators and search placeholders.',
    'The phrase authentic standard is intentionally present only on this page.',
    'No real experiment, structure or compound is represented here.',
]


def sample_pdf(pages=None):
    pages=[PAGE_ONE,PAGE_TWO,[]] if pages is None else pages
    font=3+2*len(pages)
    objs=[
        b'<< /Type /Catalog /Pages 2 0 R >>',
        ('<< /Type /Pages /Count '+str(len(pages))+' /Kids ['+
            ' '.join(f'{3+2*i} 0 R' for i in range(len(pages)))+'] >>').encode(),
    ]
    for i,lines in enumerate(pages):
        content=4+2*i
        objs.append((f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources '
                     f'<< /Font << /F1 {font} 0 R >> >> /Contents {content} 0 R >>').encode())
        cmds=[b'BT /F1 11 Tf 45 733 Td 20 TL']
        for ln in lines:
            raw=ln.encode('cp1252').replace(b'\\',b'\\\\').replace(b'(',b'\\(').replace(b')',b'\\)')
            cmds.append(b'('+raw+b') Tj T*')
        cmds.append(b'ET')
        stream=b'\n'.join(cmds)+b'\n'
        objs.append(b'<< /Length '+str(len(stream)).encode()+b' >>\nstream\n'+stream+b'endstream')
    objs.append(b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>')
    chunks=[b'%PDF-1.4\n% Synthetic fixture\n'];ofs=[0];size=len(chunks[0])
    for i,item in enumerate(objs,1):
        ofs.append(size);raw=f'{i} 0 obj\n'.encode()+item+b'\nendobj\n';size+=len(raw);chunks.append(raw)
    tail=(f'xref\n0 {len(ofs)}\n0000000000 65535 f \n'+
          ''.join(f'{x:010d} 00000 n \n' for x in ofs[1:])+
          f'trailer\n<< /Size {len(ofs)} /Root 1 0 R >>\nstartxref\n{size}\n%%EOF\n')
    return b''.join(chunks)+tail.encode()


if __name__=='__main__':
    Path(sys.argv[1]).write_bytes(sample_pdf())
