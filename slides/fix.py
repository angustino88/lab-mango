import zipfile, shutil, sys
import os; d=os.path.dirname(os.path.abspath(__file__)); src=d+'/Lab_Mango_Overview.pptx'; tmp=d+'/tmp.pptx'
zin=zipfile.ZipFile(src); zout=zipfile.ZipFile(tmp,'w',zipfile.ZIP_DEFLATED)
for it in zin.infolist():
    if it.filename.endswith('/'): continue
    d=zin.read(it.filename)
    if it.filename=='ppt/slides/slide1.xml':
        d=d.decode().replace('</a:r><a:pPr indent="0" marL="0"><a:buNone/></a:pPr>','</a:r>').encode()
    zout.writestr(it,d)
zout.close(); shutil.move(tmp,src)
