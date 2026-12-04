"""Read graphics assets in an isolated optional-interop library process."""
import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'runtime/interop-site'))
try:
    file=Path(sys.argv[1])
    if file.suffix.lower()=='.pdf':
        from pypdf import PdfReader
        doc=PdfReader(file,strict=True)
        if doc.is_encrypted or not doc.pages:raise ValueError('Use a nonempty unencrypted PDF')
        result={'ok':True,'pages':len(doc.pages)}
    else:
        from PIL import Image
        with Image.open(file) as image:
            width,height=image.size;image.verify()
        result={'ok':True,'width_px':width,'height_px':height}
except Exception as error:result={'ok':False,'error':str(error),'optional_interop_required':True}
sys.stdout.reconfigure(encoding='utf-8');print(json.dumps(result,ensure_ascii=False))
raise SystemExit(0 if result['ok'] else 1)
