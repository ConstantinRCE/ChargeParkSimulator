import zipfile, os, sys
src, out = sys.argv[1], sys.argv[2]
if os.path.exists(out): os.remove(out)
with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
    ct=os.path.join(src,'[Content_Types].xml'); z.write(ct,'[Content_Types].xml')
    for root,_,files in os.walk(src):
        for f in files:
            full=os.path.join(root,f); rel=os.path.relpath(full,src).replace(os.sep,'/')
            if rel!='[Content_Types].xml': z.write(full,rel)
