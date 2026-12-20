import io
import os
import zipfile
from pathlib import Path
from typing import Optional

import fitz
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from PIL import Image, UnidentifiedImageError


def format_target_label(target_mb: float) -> str:
    if target_mb == 0.5:
        return "500 KB"
    if target_mb == 500:
        return "500 MB"
    if target_mb == 1024:
        return "1 GB"
    return f"{target_mb:g} MB"


def safe_download_filename(filename: Optional[str]) -> str:
    """Return an ASCII-safe basename suitable for response headers."""
    basename = (filename or "upload.bin").replace("\\", "/").rsplit("/", 1)[-1]
    sanitized = "".join(
        character if 32 <= ord(character) < 127 and character != '"' else "_"
        for character in basename
    ).strip()
    return sanitized or "download.bin"


app = FastAPI(title="Under2MB", docs_url=None, redoc_url=None)
TARGET_BYTES = int(os.getenv("TARGET_BYTES", str(2 * 1024 * 1024)))
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "5120"))
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
MAX_BUFFERED_UPLOAD_MB = int(os.getenv("MAX_BUFFERED_UPLOAD_MB", "128"))
MAX_BUFFERED_UPLOAD_BYTES = MAX_BUFFERED_UPLOAD_MB * 1024 * 1024
MAX_OFFICE_UNCOMPRESSED_MB = int(os.getenv("MAX_OFFICE_UNCOMPRESSED_MB", "128"))
MAX_OFFICE_UNCOMPRESSED_BYTES = MAX_OFFICE_UNCOMPRESSED_MB * 1024 * 1024
MAX_OFFICE_MEMBER_MB = int(os.getenv("MAX_OFFICE_MEMBER_MB", "64"))
MAX_OFFICE_MEMBER_BYTES = min(MAX_OFFICE_UNCOMPRESSED_BYTES, MAX_OFFICE_MEMBER_MB * 1024 * 1024)
MAX_OFFICE_ENTRIES = int(os.getenv("MAX_OFFICE_ENTRIES", "10000"))
MAX_IMAGE_PIXELS = int(os.getenv("MAX_IMAGE_PIXELS", "20000000"))
if MAX_IMAGE_PIXELS <= 0:
    raise ValueError("MAX_IMAGE_PIXELS must be a positive integer.")
OFFICE_EXTS = {".docx", ".pptx", ".xlsx", ".docm", ".pptm", ".xlsm"}
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi"}
IMAGE_FORMATS = {
    ".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG",
    ".webp": "WEBP", ".bmp": "BMP", ".tif": "TIFF", ".tiff": "TIFF",
}
SUPPORTED_EXTS = set(IMAGE_FORMATS) | OFFICE_EXTS | VIDEO_EXTS | {".mp3", ".pdf"}

INDEX = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#101114">
<title>Under2MB — File compression</title>
<style>
:root{color-scheme:dark;--bg:#101114;--panel:#191a20;--line:#30313a;--muted:#9b9da9;--text:#f5f5f7;--accent:#c7f36b;--danger:#ff8f8f}
*{box-sizing:border-box}body{margin:0;background:radial-gradient(ellipse at 50% -20%,#292c31 0,transparent 55%),var(--bg);color:var(--text);font:15px/1.5 Inter,ui-sans-serif,system-ui,-apple-system,Segoe UI,sans-serif}
.wrap{max-width:980px;margin:auto;padding:30px 22px 70px}.top{display:flex;align-items:center;justify-content:space-between;margin-bottom:70px}.brand{font-weight:800;letter-spacing:-.8px;font-size:20px}.brand span{color:var(--accent)}.pill{font-size:12px;border:1px solid var(--line);padding:7px 11px;border-radius:999px;color:var(--muted)}
.hero{text-align:center;margin-bottom:34px}.eyebrow{color:var(--accent);font-size:12px;letter-spacing:2px;font-weight:750}.hero h1{font-size:clamp(38px,7vw,66px);line-height:1.02;letter-spacing:-3px;margin:14px 0}.hero p{color:var(--muted);max-width:570px;margin:0 auto}
.panel{background:rgba(25,26,32,.94);border:1px solid var(--line);border-radius:22px;padding:22px;max-width:760px;margin:0 auto;box-shadow:0 22px 70px #0003}
.drop{min-height:245px;border:1.5px dashed #4c4e59;border-radius:16px;display:flex;align-items:center;justify-content:center;text-align:center;padding:26px;cursor:pointer;transition:.2s;background:#ffffff03}.drop.over{border-color:var(--accent);background:#c7f36b0b}.upload-icon{width:54px;height:54px;border-radius:17px;background:#c7f36b18;color:var(--accent);display:grid;place-items:center;margin:0 auto 14px;font-size:25px}.drop h2{font-size:18px;margin:0 0 5px}.drop p{color:var(--muted);margin:0 0 15px;font-size:13px}.btn{border:0;border-radius:11px;padding:12px 17px;background:var(--accent);color:#171a11;font-weight:800;cursor:pointer;font-size:14px}.btn:disabled{opacity:.5;cursor:not-allowed}.subtle{font-size:12px;color:var(--muted);margin-top:14px}.file-row{display:flex;align-items:center;gap:13px;padding:15px 0;border-bottom:1px solid var(--line);margin-top:6px}.file-icon{width:44px;height:48px;display:grid;place-items:center;border-radius:10px;background:#292b33;color:var(--accent);font-size:11px;font-weight:800}.file-info{flex:1;min-width:0}.file-name{font-weight:650;overflow-wrap:anywhere}.file-meta{font-size:12px;color:var(--muted)}.remove{background:transparent;color:var(--muted);border:0;cursor:pointer;font-size:19px}.actions{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-top:18px;flex-wrap:wrap}.status{margin-top:18px;border-radius:12px;padding:14px;background:#22242a;color:var(--muted);display:none;overflow-wrap:anywhere}.status.show{display:block}.status.ok{color:#d7ff9b;background:#25301c}.status.bad{color:#ffb2b2;background:#351f23}.progress-label{font-size:12px;color:var(--muted);text-align:center;margin-top:8px;min-height:18px}
.progress{height:4px;background:#343640;border-radius:9px;margin-top:12px;overflow:hidden;display:none}.progress span{display:block;width:35%;height:100%;background:var(--accent);animation:move 1s infinite alternate}@keyframes move{to{transform:translateX(180%)}}.features{display:grid;grid-template-columns:repeat(3,1fr);gap:13px;margin:22px auto 0;max-width:760px}.feature{border:1px solid var(--line);border-radius:15px;padding:17px;background:#ffffff03}.feature b{display:block;font-size:13px;margin:6px 0}.feature p{font-size:12px;color:var(--muted);margin:0}.foot{max-width:760px;margin:23px auto 0;color:#858793;font-size:12px;text-align:center}.foot strong{color:#c3c4cb}@media(max-width:600px){.top{margin-bottom:46px}.features{grid-template-columns:1fr}.panel{padding:13px}.hero h1{letter-spacing:-2px}.actions .btn{width:100%}}
</style>
</head>
<body><main class="wrap">
<header class="top"><div class="brand">under<span>2</span>mb<span>.</span></div><div class="pill">PRIVATE · FORMAT-AWARE</div></header>
<section class="hero"><div class="eyebrow">LESS WEIGHT. SAME FORMAT.</div><h1>Your files, <span style="color:var(--accent)">lighter.</span></h1><p>Choose how small your file should be and pick an output format for supported images and videos. If a file can't reach the target safely, we'll tell you.</p></section>
<section class="panel">
<div class="drop" id="drop"><div><div class="upload-icon">↑</div><h2>Drop your file here</h2><p>or select a file from your device</p><button class="btn" id="choose" type="button">Choose file</button><div class="subtle">Videos up to MAXVIDEO_LIMIT · other files up to MAXBUFFERED_LIMIT · MP4, MOV, M4V, MKV, WEBM, AVI, MP3, PDF, JPG, PNG, WEBP, BMP, TIFF, DOCX, DOCM, PPTX, PPTM, XLSX, XLSM</div></div></div>
<div class="actions" style="margin:0 0 14px"><label for="target" style="color:var(--muted);font-size:13px">Target maximum size</label><select id="target" style="background:#22242a;color:var(--text);border:1px solid var(--line);border-radius:10px;padding:10px 12px"><option value="0.5">500 KB</option><option value="1">1 MB</option><option value="2" selected>2 MB</option><option value="5">5 MB</option><option value="10">10 MB</option></select><label for="outputFormat" style="color:var(--muted);font-size:13px">Output format</label><select id="outputFormat" style="background:#22242a;color:var(--text);border:1px solid var(--line);border-radius:10px;padding:10px 12px"><option value="original">Keep original</option></select></div>
<input id="file" type="file" accept=".mp3,.mp4,.mov,.m4v,.mkv,.webm,.avi,.pdf,.jpg,.jpeg,.png,.webp,.bmp,.tif,.tiff,.docx,.pptx,.xlsx,.docm,.pptm,.xlsm" hidden>
<div id="picked" style="display:none"><div class="file-row"><div class="file-icon" id="ext">FILE</div><div class="file-info"><div class="file-name" id="filename"></div><div class="file-meta" id="filesize"></div></div><button class="remove" id="remove" title="Remove file" aria-label="Remove file">×</button></div>
<div class="actions"><span class="subtle" style="margin:0">Target: under <span id="targetLabel">2 MB</span></span><button class="btn" id="compress">Compress file ↗</button></div></div>
<div class="progress" id="progress"><span></span></div><div class="progress-label" id="progressLabel" aria-live="polite"></div><div class="status" id="status" role="status" aria-live="polite"></div>
</section>
<section class="features"><div class="feature"><span>↘</span><b>Choose output format</b><p>Convert supported images and videos to the format you need.</p></div><div class="feature"><span>◎</span><b>Honest results</b><p>No fake success if a file remains above the size target.</p></div><div class="feature"><span>⌁</span><b>Short-lived processing</b><p>Files use temporary processing storage and are deleted after processing.</p></div></section>
<div class="foot"><strong>Note:</strong> Not every file can be reduced below 2 MB without losing content or changing format. Office files may compress only slightly. Images that need processing are limited to __MAX_IMAGE_PIXELS__ decoded pixels; resize larger images before uploading. Avoid uploading sensitive documents to a public deployment.</div>
</main>
<script>
const MAXVIDEO_MB=__MAXVIDEO_MB__;
const MAXBUFFERED_MB=__MAXBUFFERED_MB__;
const MAX_CLIENT_PIXELS=__MAX_IMAGE_PIXELS_JS__;
async function optimizeImageBeforeUpload(file,targetBytes){
  const ext=file.name.toLowerCase().split('.').pop();
  if(!['jpg','jpeg','png','webp'].includes(ext)||file.size<=targetBytes||file.size>80*1024*1024)return file;
  let bitmap;
  try{bitmap=await createImageBitmap(file)}catch{return file}
  try{
    if(bitmap.width*bitmap.height>MAX_CLIENT_PIXELS)return file;
    const canvas=document.createElement('canvas');
    const ctx=canvas.getContext('2d',{alpha:ext==='png'});
    const mime=ext==='jpg'||ext==='jpeg'?'image/jpeg':ext==='webp'?'image/webp':'image/png';
    const qualities=mime==='image/png'?[undefined]:[0.86,0.76,0.66,0.56,0.46,0.36];
    const scales=[1,0.85,0.7,0.55,0.4,0.3];
    let best=null;
    for(const scale of scales){
      canvas.width=Math.max(1,Math.round(bitmap.width*scale));
      canvas.height=Math.max(1,Math.round(bitmap.height*scale));
      ctx.clearRect(0,0,canvas.width,canvas.height);
      ctx.drawImage(bitmap,0,0,canvas.width,canvas.height);
      for(const quality of qualities){
        const blob=await new Promise(resolve=>canvas.toBlob(resolve,mime,quality));
        if(!blob)continue;
        if(!best||blob.size<best.size)best=blob;
        if(blob.size<targetBytes)return new File([blob],file.name,{type:mime,lastModified:file.lastModified});
      }
    }
    return best&&best.size<file.size?new File([best],file.name,{type:mime,lastModified:file.lastModified}):file;
  }finally{bitmap.close?.()}
}

const VIDEO_EXTS=new Set(['.mp4','.mov','.m4v','.mkv','.webm','.avi']);
function uploadLimitFor(file){
  const dot=file.name.lastIndexOf('.');
  const ext=dot>=0?file.name.slice(dot).toLowerCase():'';
  const isVideo=VIDEO_EXTS.has(ext);
  const mb=isVideo?MAXVIDEO_MB:MAXBUFFERED_MB;
  const label=mb>=1024?(mb/1024)+' GB':mb+' MB';
  return {bytes:mb*1048576,label};
}
const fileInput=document.querySelector('#file'), drop=document.querySelector('#drop'), picked=document.querySelector('#picked'), statusBox=document.querySelector('#status'), progress=document.querySelector('#progress'), targetInput=document.querySelector('#target');
const targetLabel=document.querySelector('#targetLabel'), outputFormatInput=document.querySelector('#outputFormat');
targetInput.addEventListener('change',()=>{targetLabel.textContent=formatTargetLabel(Number(targetInput.value))});
function updateOutputFormats(file){
  const dot=file.name.lastIndexOf('.'),ext=dot>=0?file.name.slice(dot).toLowerCase():'';
  const imageExts=['.jpg','.jpeg','.png','.webp','.bmp','.tif','.tiff'];
  const videoExts=['.mp4','.mov','.m4v','.mkv','.webm','.avi'];
  let options=[['original','Keep original']];
  if(imageExts.includes(ext))options=options.concat([['jpeg','JPG / JPEG'],['png','PNG'],['webp','WEBP']]);
  else if(videoExts.includes(ext))options=options.concat([['mp4','MP4'],['webm','WEBM'],['mov','MOV']]);
  outputFormatInput.innerHTML=options.map(x=>'<option value="'+x[0]+'">'+x[1]+'</option>').join('');
  outputFormatInput.disabled=options.length===1;
  outputFormatInput.value='original';
}
let selected=null;
function fmt(n){if(n<1024)return n+' B';if(n<1048576)return (n/1024).toFixed(1)+' KB';if(n<1073741824)return (n/1048576).toFixed(2)+' MB';return (n/1073741824).toFixed(2)+' GB'}
function formatTargetLabel(value){if(value===0.5)return '500 KB';if(value===500)return '500 MB';if(value===1024)return '1 GB';return value+' MB'}
function updateTargetOptions(file){const dot=file.name.lastIndexOf('.'),ext=dot>=0?file.name.slice(dot).toLowerCase():'';const isVideo=['.mp4','.mov','.m4v','.mkv','.webm','.avi'].includes(ext);const options=[['0.5','500 KB'],['1','1 MB'],['2','2 MB'],['5','5 MB'],['10','10 MB']];if(isVideo)options.push(['500','500 MB'],['1024','1 GB']);targetInput.innerHTML=options.map(x=>'<option value="'+x[0]+'">'+x[1]+'</option>').join('');targetInput.value='2';targetLabel.textContent=formatTargetLabel(2)}
function showStatus(msg,kind=''){statusBox.className='status show '+kind;statusBox.textContent=msg}
function setFile(f){if(!f)return;selected=f;updateTargetOptions(f);document.querySelector('#filename').textContent=f.name;document.querySelector('#filesize').textContent=fmt(f.size);document.querySelector('#ext').textContent=(f.name.split('.').pop()||'FILE').slice(0,5).toUpperCase();picked.style.display='block';statusBox.className='status';updateOutputFormats(f);const limit=uploadLimitFor(f);if(f.size>limit.bytes)showStatus('This file is larger than the '+limit.label+' upload limit for this format.','bad')}
function clearFile(){selected=null;fileInput.value='';picked.style.display='none';statusBox.className='status';progress.style.display='none'}
document.querySelector('#choose').onclick=()=>fileInput.click();drop.onclick=e=>{if(e.target.id!=='choose')fileInput.click()};fileInput.onchange=()=>setFile(fileInput.files[0]);document.querySelector('#remove').onclick=clearFile;
for(const ev of ['dragenter','dragover'])drop.addEventListener(ev,e=>{e.preventDefault();drop.classList.add('over')});for(const ev of ['dragleave','drop'])drop.addEventListener(ev,e=>{e.preventDefault();drop.classList.remove('over')});drop.addEventListener('drop',e=>setFile(e.dataTransfer.files[0]));
document.querySelector('#compress').onclick=async()=>{
if(!selected)return;
const uploadLimit=uploadLimitFor(selected);
if(selected.size>uploadLimit.bytes){showStatus(`This file exceeds the ${uploadLimit.label} upload limit for this format.`,'bad');return}
const btn=document.querySelector('#compress'),label=document.querySelector('#progressLabel');
btn.disabled=true;progress.style.display='block';label.textContent='Preparing upload…';showStatus('Uploading your file…');
let uploadFile=selected;
const targetBytes=Number(targetInput.value)*1048576;
if(selected.type.startsWith('image/')&&selected.size>targetBytes){
  label.textContent='Optimizing image locally before upload…';
  try{uploadFile=await optimizeImageBeforeUpload(selected,targetBytes)}catch{uploadFile=selected}
}
const fd=new FormData();fd.append('file',uploadFile,selected.name);fd.append('target_mb',targetInput.value);fd.append('output_format',outputFormatInput.value);
const xhr=new XMLHttpRequest();xhr.open('POST','/api/compress');xhr.responseType='blob';
const uploadStarted=performance.now();
xhr.upload.onprogress=e=>{if(e.lengthComputable){const pct=Math.round(e.loaded/e.total*100);const elapsed=Math.max(.25,(performance.now()-uploadStarted)/1000);const mbps=(e.loaded/1048576)/elapsed;const remaining=Math.max(0,(e.total-e.loaded)/1048576);const eta=mbps>0?Math.ceil(remaining/mbps):0;label.textContent=pct<100?`Uploading… ${pct}% · ${mbps.toFixed(1)} MB/s · ~${eta}s left`:'Upload complete — compressing on the server…';const bar=progress.querySelector('span');if(bar)bar.style.width=pct+'%'}};
xhr.upload.onload=()=>{label.textContent='Upload complete — compressing on the server…';showStatus('Your file is uploaded. Compression is in progress…')};
xhr.onload=async()=>{
try{
if(xhr.status<200||xhr.status>=300){
let message='Compression failed.';
try{const raw=await xhr.response.text();const parsed=JSON.parse(raw);message=parsed.detail||message}catch{}
throw new Error(message)
}
const blob=xhr.response;const outName=xhr.getResponseHeader('X-Output-Filename')||selected.name;const size=Number(xhr.getResponseHeader('X-Output-Size')||blob.size);const targetBytes=Number(targetInput.value)*1048576;
if(size>=targetBytes)throw new Error(`The compressed result is ${fmt(size)}, still above the selected ${targetLabel.textContent} target. No download was produced.`);
const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=outName;document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
showStatus(`Done — ${fmt(selected.size)} → ${fmt(size)}. Your download is ready.`,'ok');label.textContent='Compression complete.'
}catch(e){showStatus(e.message||'Something went wrong.','bad');label.textContent=''}
finally{btn.disabled=false;progress.style.display='none'}
};
xhr.onerror=()=>{showStatus('Network error during upload or compression. Please retry.','bad');btn.disabled=false;progress.style.display='none';label.textContent=''};
xhr.onabort=()=>{showStatus('Upload was cancelled.','bad');btn.disabled=false;progress.style.display='none';label.textContent=''};
xhr.send(fd);
};
</script></body></html>""".replace("MAXMB_VALUE", "__MAXMB__").replace("MAXMB MB", "__MAXMB__ MB")

@app.get("/health")
def health():
    """Lightweight health check for the hosting platform."""
    return {"status": "ok"}


@app.get("/api/capabilities")
def capabilities():
    """Expose supported formats and configured upload/target limits to clients."""
    return {
        "formats": {
            "images": sorted(IMAGE_FORMATS.keys()),
            "image_output_formats": ["original", "jpeg", "png", "webp"],
            "video_output_formats": ["original", "mp4", "webm", "mov"],
            "audio": [".mp3"],
            "video": sorted(VIDEO_EXTS),
            "documents": [".pdf"],
            "pdf_tools": ["compress", "merge", "extract"],
            "office": sorted(OFFICE_EXTS),
        },
        "max_upload_mb": MAX_UPLOAD_MB,
        "max_video_upload_mb": MAX_UPLOAD_MB,
        "max_buffered_upload_mb": min(MAX_UPLOAD_MB, MAX_BUFFERED_UPLOAD_MB),
        "max_image_pixels": MAX_IMAGE_PIXELS,
        "target_sizes_mb": [0.5, 1, 2, 5, 10, 500, 1024],
        "video_requires_ffmpeg": True,
    }


@app.get("/", response_class=HTMLResponse)
def home():
    video_limit_label = f"{MAX_UPLOAD_MB / 1024:g} GB" if MAX_UPLOAD_MB >= 1024 else f"{MAX_UPLOAD_MB} MB"
    buffered_limit_mb = min(MAX_UPLOAD_MB, MAX_BUFFERED_UPLOAD_MB)
    buffered_limit_label = f"{buffered_limit_mb / 1024:g} GB" if buffered_limit_mb >= 1024 else f"{buffered_limit_mb} MB"
    page = (
        INDEX.replace("__MAXVIDEO_MB__", str(MAX_UPLOAD_MB))
        .replace("__MAXBUFFERED_MB__", str(buffered_limit_mb))
        .replace("MAXVIDEO_LIMIT", video_limit_label)
        .replace("MAXBUFFERED_LIMIT", buffered_limit_label)
        .replace("__MAX_IMAGE_PIXELS__", f"{MAX_IMAGE_PIXELS:,}")
        .replace("__MAX_IMAGE_PIXELS_JS__", str(MAX_IMAGE_PIXELS))
    )
    return HTMLResponse(page)

def load_image_with_pixel_limit(data: bytes) -> Image.Image:
    """Decode an image only after its declared dimensions pass the pixel budget."""
    try:
        with Image.open(io.BytesIO(data)) as source:
            pixel_count = source.width * source.height
            if pixel_count > MAX_IMAGE_PIXELS:
                raise ValueError(
                    f"Image has {pixel_count:,} pixels, exceeding the "
                    f"{MAX_IMAGE_PIXELS:,}-pixel processing limit. Resize it before uploading."
                )
            source.load()
            return source.copy()
    except Image.DecompressionBombError as exc:
        raise ValueError(
            f"Image exceeds the {MAX_IMAGE_PIXELS:,}-pixel processing limit. Resize it before uploading."
        ) from exc


def compress_image(data: bytes, ext: str, target_bytes: Optional[int] = None) -> bytes:
    """Compress while retaining the input image format; downscale only as needed."""
    image = load_image_with_pixel_limit(data)
    fmt = IMAGE_FORMATS[ext]
    if fmt == "JPEG" and image.mode not in ("RGB", "L"):
        if "A" in image.getbands():
            background = Image.new("RGB", image.size, "white")
            background.paste(image, mask=image.getchannel("A"))
            image = background
        else:
            image = image.convert("RGB")

    scales = [1.0, 0.85, 0.70, 0.55, 0.40, 0.30, 0.20]
    qualities = [84, 76, 68, 58, 48, 38] if fmt in {"JPEG", "WEBP"} else [None]
    best = None
    for scale in scales:
        candidate = image if scale == 1.0 else image.resize(
            (max(1, int(image.width * scale)), max(1, int(image.height * scale))),
            Image.Resampling.LANCZOS,
        )
        for quality in qualities:
            output = io.BytesIO()
            if fmt == "JPEG":
                candidate.save(output, format="JPEG", quality=quality, optimize=True, progressive=True)
            elif fmt == "WEBP":
                candidate.save(output, format="WEBP", quality=quality, method=5)
            elif fmt == "PNG":
                candidate.save(output, format="PNG", optimize=True, compress_level=9)
            elif fmt == "TIFF":
                candidate.save(output, format="TIFF", compression="tiff_lzw")
            else:
                candidate.save(output, format="BMP")
            result = output.getvalue()
            if best is None or len(result) < len(best):
                best = result
            if target_bytes is None or len(result) < target_bytes:
                return result
    if target_bytes is not None:
        raise ValueError(
            f"This {fmt} image could not be reduced below {target_bytes / 1048576:.2f} MB "
            "without changing its format. Choose a larger target or use JPG conversion."
        )
    return best or b""


def convert_compress_image(data: bytes, output_format: str, target_bytes: int) -> bytes:
    """Convert an image to JPEG, PNG or WEBP and reduce it to the selected size target."""
    fmt = {"jpeg": "JPEG", "png": "PNG", "webp": "WEBP"}[output_format]
    image = load_image_with_pixel_limit(data)
    if fmt == "JPEG" and image.mode not in ("RGB", "L"):
        # JPEG has no alpha channel; composite transparent pixels onto white.
        if "A" in image.getbands() or "transparency" in image.info:
            rgba = image.convert("RGBA")
            background = Image.new("RGB", rgba.size, "white")
            background.paste(rgba, mask=rgba.getchannel("A"))
            image = background
        else:
            image = image.convert("RGB")
    elif fmt == "PNG" and image.mode not in ("1", "L", "LA", "P", "RGB", "RGBA", "I", "I;16", "F"):
        image = image.convert("RGBA" if "A" in image.getbands() else "RGB")

    # Try sensible quality levels first; progressively downscale only if needed.
    scales = [1.0, 0.85, 0.70, 0.55, 0.40, 0.30]
    qualities = [88, 80, 72, 64, 55, 45, 35] if fmt in {"JPEG", "WEBP"} else [None]
    for scale in scales:
        candidate = image
        if scale < 1:
            dimensions = (max(1, int(image.width * scale)), max(1, int(image.height * scale)))
            candidate = image.resize(dimensions, Image.Resampling.LANCZOS)
        for quality in qualities:
            output = io.BytesIO()
            if fmt == "JPEG":
                candidate.save(output, format="JPEG", quality=quality, optimize=True, progressive=True)
            elif fmt == "WEBP":
                candidate.save(output, format="WEBP", quality=quality, method=5)
            else:
                candidate.save(output, format="PNG", optimize=True, compress_level=9)
            result = output.getvalue()
            if len(result) < target_bytes:
                return result
    raise ValueError("This image could not reach the selected size target, even after reducing quality or dimensions. Try a larger target size.")


async def stream_upload_to_path(
    upload: UploadFile,
    destination: Path,
    max_bytes: int,
    *,
    chunk_size: int = 1024 * 1024,
    limit_detail: str = "Upload exceeds the configured size limit.",
) -> int:
    """Copy an upload to disk in bounded chunks and enforce its byte limit."""
    uploaded = 0
    try:
        with destination.open("wb") as output:
            while True:
                chunk = await upload.read(chunk_size)
                if not chunk:
                    break
                uploaded += len(chunk)
                if uploaded > max_bytes:
                    raise HTTPException(status_code=413, detail=limit_detail)
                output.write(chunk)
    finally:
        await upload.close()
    return uploaded


def compress_mp3_file(source: Path, target_bytes: int) -> Path:
    """Re-encode an MP3 from disk at progressively lower bitrates."""
    import shutil
    import subprocess

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("MP3 compression requires FFmpeg, but FFmpeg is not installed on this server.")

    bitrates = ["128k", "96k", "64k", "48k", "32k"]
    last_error = ""
    had_successful_encode = False
    for bitrate in bitrates:
        output = source.with_name(f"output-{bitrate}.mp3")
        command = [
            ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(source), "-vn", "-codec:a", "libmp3lame",
            "-b:a", bitrate, "-map_metadata", "0", str(output),
        ]
        try:
            run = subprocess.run(command, capture_output=True, text=True, timeout=180, check=False)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("MP3 compression timed out. Try a shorter audio file.") from exc
        if run.returncode != 0 or not output.exists() or output.stat().st_size == 0:
            last_error = (run.stderr or "FFmpeg could not decode this MP3.").strip()[-500:]
            output.unlink(missing_ok=True)
            continue
        had_successful_encode = True
        if output.stat().st_size < target_bytes:
            return output
        output.unlink(missing_ok=True)

    if last_error and not had_successful_encode:
        raise RuntimeError("FFmpeg could not process this MP3: " + last_error)
    raise ValueError("MP3 was re-encoded at 128, 96, 64, 48 and 32 kbps but still could not reach the target size.")

def compress_video_file(source: Path, output: Path, ext: str, target_bytes: int) -> Path:
    """Use a small, target-driven encode ladder instead of up to twenty slow encodes."""
    import json
    import shutil
    import subprocess

    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise RuntimeError("Video compression requires FFmpeg and FFprobe on the server.")

    probe = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height",
         "-of", "json", str(source)],
        capture_output=True, text=True, timeout=90, check=False,
    )
    if probe.returncode != 0:
        raise RuntimeError("Could not inspect this video: " + (probe.stderr or "Invalid video").strip()[-300:])
    try:
        metadata = json.loads(probe.stdout)
        duration = float(metadata["format"]["duration"])
        video_stream = next(stream for stream in metadata.get("streams", []) if stream.get("codec_type") == "video")
        source_height = int(video_stream.get("height", 720))
        has_audio = any(stream.get("codec_type") == "audio" for stream in metadata.get("streams", []))
    except (ValueError, KeyError, TypeError, StopIteration, json.JSONDecodeError) as exc:
        raise ValueError("The video duration or video stream could not be determined.") from exc
    if duration <= 0:
        raise ValueError("The video has no valid duration.")

    # Reserve 10% for container overhead. Reject impossible targets before encoding.
    total_bps = int((target_bytes * 8 * 0.90) / duration)
    if total_bps < 12000:
        raise ValueError(
            "This clip is too long for the selected size target. Choose a larger target "
            "or trim the video before uploading."
        )

    if ext == ".webm":
        video_codec, audio_codec = "libvpx-vp9", "libopus"
    elif ext == ".avi":
        video_codec, audio_codec = "mpeg4", "libmp3lame"
    else:
        video_codec, audio_codec = "libx264", "aac"

    # At most three passes: avoid the old 20-pass ladder that could run for hours.
    attempts = [
        (min(720, source_height), 24000 if has_audio else 0),
        (min(480, source_height), 16000 if has_audio else 0),
        (min(360, source_height), 0),
    ]
    last_error = ""
    timeout = max(180, min(900, int(duration * 3 + 120)))
    for max_height, audio_bps in attempts:
        video_bps = total_bps - audio_bps
        if video_bps < 8000:
            continue
        output.unlink(missing_ok=True)
        vf = (
            f"scale='trunc(iw*min(1,{max_height}/ih)/2)*2':"
            f"'trunc(ih*min(1,{max_height}/ih)/2)*2'"
        )
        command = [
            ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(source), "-map", "0:v:0", "-map", "0:a:0?",
            "-vf", vf, "-c:v", video_codec, "-b:v", str(video_bps),
            "-maxrate", str(video_bps), "-bufsize", str(max(video_bps * 2, 16000)),
            "-threads", "0",
        ]
        if ext == ".webm":
            command += ["-deadline", "realtime", "-cpu-used", "6", "-row-mt", "1"]
        elif ext == ".avi":
            command += ["-qmin", "2", "-qmax", "31"]
        else:
            command += ["-preset", "ultrafast", "-pix_fmt", "yuv420p"]
        if audio_bps:
            command += ["-c:a", audio_codec, "-b:a", str(audio_bps)]
        else:
            command += ["-an"]
        command += ["-map_metadata", "0"]
        if ext in {".mp4", ".m4v", ".mov"}:
            command += ["-movflags", "+faststart"]
        command.append(str(output))
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
        except subprocess.TimeoutExpired as exc:
            output.unlink(missing_ok=True)
            raise RuntimeError(
                f"Video compression exceeded the {timeout // 60}-minute processing limit. "
                "Try a shorter clip or a larger target."
            ) from exc
        if result.returncode != 0 or not output.exists() or output.stat().st_size == 0:
            last_error = (result.stderr or "FFmpeg could not encode this video.").strip()[-400:]
            continue
        if output.stat().st_size < target_bytes:
            return output
        last_error = f"Encode was {output.stat().st_size / 1048576:.2f} MB, above target."
    output.unlink(missing_ok=True)
    if last_error:
        raise ValueError(
            "The fast compression attempts could not meet the selected target. "
            + last_error + " Choose a larger target or trim the clip."
        )
    raise ValueError("This video cannot fit the selected size target. Choose a larger target or trim the clip.")


def compress_pdf(data: bytes, target_bytes: Optional[int] = None) -> bytes:
    """Optimize a PDF; when needed, rewrite oversized embedded images at lower DPI/quality."""
    document = fitz.open(stream=data, filetype="pdf")
    try:
        optimized = document.tobytes(
            garbage=4, deflate=True, clean=True, deflate_images=True, deflate_fonts=True
        )
    finally:
        document.close()
    if target_bytes is None or len(optimized) < target_bytes:
        return optimized

    best = optimized
    # PyMuPDF rewrites image streams while preserving text, vector content and page geometry.
    # Use a short quality ladder to avoid repeatedly rasterizing entire PDF pages.
    profiles = [(300, 150, 72), (220, 120, 62), (150, 100, 52), (120, 72, 42)]
    for dpi_threshold, dpi_target, quality in profiles:
        candidate_doc = fitz.open(stream=data, filetype="pdf")
        try:
            if hasattr(candidate_doc, "rewrite_images"):
                candidate_doc.rewrite_images(
                    dpi_threshold=dpi_threshold,
                    dpi_target=dpi_target,
                    quality=quality,
                    lossy=True,
                    lossless=True,
                    bitonal=True,
                    color=True,
                    gray=True,
                )
            else:
                # Older PyMuPDF fallback: leave the optimized PDF unchanged rather than
                # risk rewriting page content with an unsupported API.
                break
            candidate = candidate_doc.tobytes(
                garbage=4, deflate=True, clean=True, deflate_images=True, deflate_fonts=True
            )
        finally:
            candidate_doc.close()
        if len(candidate) < len(best):
            best = candidate
        if len(best) < target_bytes:
            return best
    return best


def repack_office(data: bytes) -> bytes:
    """Repack an Office ZIP while bounding archive expansion and entry count."""
    src = io.BytesIO(data)
    dest = io.BytesIO()
    with zipfile.ZipFile(src, "r") as zin, zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zout:
        entries = zin.infolist()
        if len(entries) > MAX_OFFICE_ENTRIES:
            raise ValueError(f"Office archive contains too many entries (limit: {MAX_OFFICE_ENTRIES}).")

        declared_total = 0
        actual_total = 0
        for item in entries:
            if item.flag_bits & 0x1:
                raise ValueError("Encrypted Office archives are not supported.")
            if item.file_size > MAX_OFFICE_MEMBER_BYTES:
                raise ValueError(
                    f"An Office archive entry exceeds the {MAX_OFFICE_MEMBER_MB} MB per-entry limit."
                )
            declared_total += item.file_size
            if declared_total > MAX_OFFICE_UNCOMPRESSED_BYTES:
                raise ValueError(
                    f"Office archive expands beyond the {MAX_OFFICE_UNCOMPRESSED_MB} MB uncompressed-size limit."
                )

            # Stream each member into the output archive. Do not call zin.read(),
            # which would allocate the full uncompressed member in memory.
            info = zipfile.ZipInfo(item.filename, date_time=item.date_time)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = item.external_attr
            info.create_system = item.create_system
            member_actual = 0
            with zin.open(item, "r") as source, zout.open(info, "w") as target:
                while True:
                    chunk = source.read(1024 * 1024)
                    if not chunk:
                        break
                    member_actual += len(chunk)
                    actual_total += len(chunk)
                    if member_actual > MAX_OFFICE_MEMBER_BYTES:
                        raise ValueError(
                            f"An Office archive entry exceeds the {MAX_OFFICE_MEMBER_MB} MB per-entry limit."
                        )
                    if actual_total > MAX_OFFICE_UNCOMPRESSED_BYTES:
                        raise ValueError(
                            f"Office archive expands beyond the {MAX_OFFICE_UNCOMPRESSED_MB} MB uncompressed-size limit."
                        )
                    target.write(chunk)
            if member_actual != item.file_size:
                raise ValueError("Office archive entry size does not match its metadata.")
    return dest.getvalue()

def merge_pdf_documents(documents: list[bytes]) -> bytes:
    """Merge validated PDF byte streams without writing source documents to disk."""
    if len(documents) < 2:
        raise ValueError("Upload at least two PDF files to merge.")
    if len(documents) > 20:
        raise ValueError("A maximum of 20 PDF files can be merged at once.")

    merged = fitz.open()
    try:
        total_pages = 0
        for index, payload in enumerate(documents, start=1):
            try:
                source = fitz.open(stream=payload, filetype="pdf")
            except Exception as exc:
                raise ValueError(f"File {index} is not a valid PDF.") from exc
            try:
                if source.needs_pass:
                    raise ValueError(f"File {index} is password-protected and cannot be merged.")
                if source.page_count == 0:
                    raise ValueError(f"File {index} contains no pages.")
                total_pages += source.page_count
                if total_pages > 500:
                    raise ValueError("A maximum of 500 pages can be merged at once.")
                merged.insert_pdf(source, links=True, annots=True)
            finally:
                source.close()
        result = merged.tobytes(garbage=4, deflate=True, clean=True)
    finally:
        merged.close()

    # Re-open the generated bytes so callers never receive an invalid PDF.
    check = fitz.open(stream=result, filetype="pdf")
    try:
        if check.page_count != total_pages:
            raise ValueError("The merged PDF failed page-count verification.")
    finally:
        check.close()
    return result


def parse_pdf_page_ranges(value: str, page_count: int) -> list[int]:
    """Parse 1-based comma-separated pages/ranges into zero-based page indices."""
    import re

    if not isinstance(value, str) or not value.strip() or len(value) > 1000:
        raise ValueError("Provide page numbers or ranges, for example 1-3,5.")
    selected = []
    seen = set()
    for part in value.split(","):
        token = part.strip()
        if not re.fullmatch(r"\d+(?:-\d+)?", token):
            raise ValueError("Use comma-separated page numbers and ranges, for example 1-3,5.")
        bounds = token.split("-")
        start, end = int(bounds[0]), int(bounds[-1])
        if start < 1 or end < start or end > page_count:
            raise ValueError(f"Page selection must be between 1 and {page_count}, with ranges in ascending order.")
        for page in range(start, end + 1):
            if page in seen:
                raise ValueError("A page cannot be selected more than once.")
            seen.add(page)
            selected.append(page - 1)
            if len(selected) > 500:
                raise ValueError("A maximum of 500 pages can be extracted at once.")
    return selected


def extract_pdf_pages(payload: bytes, page_ranges: str) -> bytes:
    """Extract selected pages in requested order and verify the generated PDF."""
    try:
        source = fitz.open(stream=payload, filetype="pdf")
    except Exception as exc:
        raise ValueError("The uploaded file is not a valid PDF.") from exc
    try:
        if source.needs_pass:
            raise ValueError("Password-protected PDFs cannot be extracted.")
        if source.page_count == 0:
            raise ValueError("The PDF contains no pages.")
        pages = parse_pdf_page_ranges(page_ranges, source.page_count)
        output = fitz.open()
        try:
            for page in pages:
                output.insert_pdf(source, from_page=page, to_page=page, links=True, annots=True)
            result = output.tobytes(garbage=4, deflate=True, clean=True)
        finally:
            output.close()
    finally:
        source.close()

    check = fitz.open(stream=result, filetype="pdf")
    try:
        if check.page_count != len(pages):
            raise ValueError("The extracted PDF failed page-count verification.")
    finally:
        check.close()
    return result


@app.post("/api/pdf/merge")
async def merge_pdf(files: list[UploadFile] = File(...)):
    """Merge 2–20 PDFs, bounded by the configured in-memory upload limit."""
    if len(files) < 2:
        raise HTTPException(400, "Upload at least two PDF files to merge.")
    if len(files) > 20:
        raise HTTPException(400, "A maximum of 20 PDF files can be merged at once.")

    documents = []
    total_bytes = 0
    try:
        for uploaded in files:
            filename = safe_download_filename(uploaded.filename)
            if Path(filename).suffix.lower() != ".pdf":
                raise HTTPException(415, f"{filename} is not a PDF file.")
            chunks = []
            while True:
                chunk = await uploaded.read(1024 * 1024)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > MAX_BUFFERED_UPLOAD_BYTES:
                    raise HTTPException(
                        413,
                        f"Combined PDF uploads exceed the {MAX_BUFFERED_UPLOAD_MB} MB processing limit.",
                    )
                chunks.append(chunk)
            if not chunks:
                raise HTTPException(400, f"{filename} is empty.")
            documents.append(b"".join(chunks))

        try:
            output = await run_in_threadpool(merge_pdf_documents, documents)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except Exception as exc:
            raise HTTPException(422, "The PDFs could not be merged. Check that each file is a valid, unencrypted PDF.") from exc

        return Response(
            content=output,
            media_type="application/pdf",
            headers={
                "X-Output-Filename": "merged.pdf",
                "X-Output-Size": str(len(output)),
                "Content-Disposition": 'attachment; filename="merged.pdf"',
                "Cache-Control": "no-store",
            },
        )
    finally:
        for uploaded in files:
            await uploaded.close()


@app.post("/api/pdf/extract")
async def extract_pdf(file: UploadFile = File(...), pages: str = Form(...)):
    """Extract selected 1-based page numbers/ranges from one bounded PDF upload."""
    try:
        filename = safe_download_filename(file.filename)
        if Path(filename).suffix.lower() != ".pdf":
            raise HTTPException(415, f"{filename} is not a PDF file.")
        chunks = []
        uploaded_bytes = 0
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            uploaded_bytes += len(chunk)
            if uploaded_bytes > MAX_BUFFERED_UPLOAD_BYTES:
                raise HTTPException(
                    413,
                    f"PDF upload exceeds the {MAX_BUFFERED_UPLOAD_MB} MB processing limit.",
                )
            chunks.append(chunk)
        if not chunks:
            raise HTTPException(400, "The uploaded PDF is empty.")
        try:
            output = await run_in_threadpool(extract_pdf_pages, b"".join(chunks), pages)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except Exception as exc:
            raise HTTPException(422, "The PDF pages could not be extracted. Check that the file is valid and unencrypted.") from exc
        return Response(
            content=output,
            media_type="application/pdf",
            headers={
                "X-Output-Filename": "extracted.pdf",
                "X-Output-Size": str(len(output)),
                "Content-Disposition": 'attachment; filename="extracted.pdf"',
                "Cache-Control": "no-store",
            },
        )
    finally:
        await file.close()


@app.post("/api/compress")
async def compress(file: UploadFile = File(...), target_mb: float = Form(2.0), output_format: str = Form("original")):
    allowed_targets = {0.5, 1.0, 2.0, 5.0, 10.0, 500.0, 1024.0}
    if target_mb not in allowed_targets:
        raise HTTPException(400, "Choose a supported target size: 500 KB, 1 MB, 2 MB, 5 MB, 10 MB, 500 MB, or 1 GB.")
    target_bytes = int(target_mb * 1024 * 1024)
    if target_mb >= 500 and Path(safe_download_filename(file.filename)).suffix.lower() not in VIDEO_EXTS:
        await file.close()
        raise HTTPException(400, "The 500 MB and 1 GB output targets are available for video files only.")
    if output_format not in {"original", "jpeg", "png", "webp", "mp4", "webm", "mov"}:
        raise HTTPException(400, "Choose a supported output format.")
    name = safe_download_filename(file.filename)
    input_ext = Path(name).suffix.lower()
    ext = input_ext
    image_outputs = {"jpeg": ".jpg", "png": ".png", "webp": ".webp"}
    video_outputs = {"mp4": ".mp4", "webm": ".webm", "mov": ".mov"}
    if output_format in image_outputs:
        if input_ext not in IMAGE_FORMATS:
            raise HTTPException(400, "JPG, PNG and WEBP conversion is available for image files only.")
        ext = image_outputs[output_format]
        name = str(Path(name).with_suffix(ext))
    elif output_format in video_outputs:
        if input_ext not in VIDEO_EXTS:
            raise HTTPException(400, "MP4, WEBM and MOV conversion is available for video files only.")
        ext = video_outputs[output_format]
        name = str(Path(name).with_suffix(ext))
    elif output_format != "original" and input_ext not in IMAGE_FORMATS and input_ext not in VIDEO_EXTS:
        raise HTTPException(400, "This file type must keep its original format.")
    if ext not in SUPPORTED_EXTS:
        await file.close()
        raise HTTPException(415, f"Format {ext or '(no extension)'} is not supported for format-preserving compression yet.")

    # Large videos are written once to a short-lived work directory and returned as a file stream.
    if input_ext in VIDEO_EXTS:
        import shutil
        import tempfile
        tmp = tempfile.mkdtemp(prefix="under2mb-video-")
        source = Path(tmp) / ("input" + input_ext)
        output = Path(tmp) / ("compressed" + ext)
        try:
            uploaded = 0
            with source.open("wb") as destination:
                while True:
                    chunk = await file.read(8 * 1024 * 1024)
                    if not chunk:
                        break
                    uploaded += len(chunk)
                    if uploaded > MAX_UPLOAD_BYTES:
                        raise HTTPException(413, f"File exceeds the {MAX_UPLOAD_MB} MB video upload limit.")
                    destination.write(chunk)
            await file.close()
            if uploaded == 0:
                raise HTTPException(400, "The uploaded file is empty.")
            if uploaded < target_bytes and output_format == "original":
                output = source
            else:
                try:
                    await run_in_threadpool(compress_video_file, source, output, ext, target_bytes)
                except ValueError as exc:
                    raise HTTPException(422, str(exc)) from exc
                except RuntimeError as exc:
                    raise HTTPException(503, str(exc)) from exc
            output_size = output.stat().st_size
            if output_size >= target_bytes:
                target_label = format_target_label(target_mb)
                raise HTTPException(422, f"Compressed video is {output_size / 1048576:.2f} MB, still above the {target_label} target.")
            media = {
                ".mp4": "video/mp4", ".m4v": "video/x-m4v", ".mov": "video/quicktime",
                ".mkv": "video/x-matroska", ".webm": "video/webm", ".avi": "video/x-msvideo",
            }.get(ext, "application/octet-stream")
            return FileResponse(
                path=output, media_type=media, filename=name,
                headers={"X-Output-Filename": name, "X-Output-Size": str(output_size), "Cache-Control": "no-store"},
                background=BackgroundTask(shutil.rmtree, tmp, ignore_errors=True),
            )
        except Exception:
            shutil.rmtree(tmp, ignore_errors=True)
            raise

    # MP3 is streamed to disk; other non-video formats remain memory-buffered.
    buffered_limit_bytes = min(MAX_UPLOAD_BYTES, MAX_BUFFERED_UPLOAD_BYTES)
    buffered_limit_mb = buffered_limit_bytes // (1024 * 1024)
    if input_ext == ".mp3":
        import shutil
        import tempfile
        tmp = tempfile.mkdtemp(prefix="under2mb-audio-")
        source = Path(tmp) / "input.mp3"
        limit_detail = (
            f"MP3 uploads are limited to {buffered_limit_mb} MB by the configured non-video upload cap."
        )
        try:
            uploaded = await stream_upload_to_path(
                file, source, buffered_limit_bytes, limit_detail=limit_detail
            )
            if uploaded == 0:
                raise HTTPException(400, "The uploaded file is empty.")
            if uploaded < target_bytes:
                output = source
            else:
                try:
                    output = await run_in_threadpool(compress_mp3_file, source, target_bytes)
                except ValueError as exc:
                    raise HTTPException(422, str(exc)) from exc
                except RuntimeError as exc:
                    raise HTTPException(503, str(exc)) from exc
            output_size = output.stat().st_size
            if output_size >= target_bytes:
                target_label = "500 KB" if target_mb == 0.5 else f"{target_mb:g} MB"
                raise HTTPException(
                    422,
                    f"Compressed MP3 is {output_size / 1048576:.2f} MB, still above the {target_label} target.",
                )
            return FileResponse(
                path=output, media_type="audio/mpeg", filename=name,
                headers={
                    "X-Output-Filename": name,
                    "X-Output-Size": str(output_size),
                    "Cache-Control": "no-store",
                },
                background=BackgroundTask(shutil.rmtree, tmp, ignore_errors=True),
            )
        except Exception:
            shutil.rmtree(tmp, ignore_errors=True)
            raise

    data = await file.read(buffered_limit_bytes + 1)
    await file.close()
    if not data:
        raise HTTPException(400, "The uploaded file is empty.")
    if len(data) > buffered_limit_bytes:
        raise HTTPException(
            413,
            f"Non-video files are limited to {buffered_limit_mb} MB because they are processed in memory. "
            f"Video uploads can use the {MAX_UPLOAD_MB} MB video limit.",
        )
    if input_ext in IMAGE_FORMATS and output_format in image_outputs:
        try:
            out = await run_in_threadpool(convert_compress_image, data, output_format, target_bytes)
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            raise HTTPException(422, str(exc) if isinstance(exc, ValueError) else "This image could not be processed. The file may be damaged or unsupported.") from exc
    elif len(data) < target_bytes and output_format == "original":
        # Return unchanged data if already under target, preserving original format exactly.
        out = data
    elif input_ext in IMAGE_FORMATS:
        try:
            out = await run_in_threadpool(compress_image, data, input_ext, target_bytes)
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            detail = str(exc) if isinstance(exc, ValueError) else "This image could not be processed. The file may be damaged or unsupported."
            raise HTTPException(422, detail) from exc
    elif ext in VIDEO_EXTS:
        try:
            out = compress_video(data, ext, target_bytes)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(503, str(exc)) from exc
    elif ext == ".pdf":
        try:
            out = await run_in_threadpool(compress_pdf, data, target_bytes)
        except Exception as exc:
            raise HTTPException(422, "This PDF could not be optimized. It may be damaged, encrypted, or unsupported.") from exc
    elif ext in OFFICE_EXTS:
        try:
            out = await run_in_threadpool(repack_office, data)
        except ValueError as exc:
            raise HTTPException(413, str(exc)) from exc
        except (zipfile.BadZipFile, KeyError, OSError, RuntimeError) as exc:
            raise HTTPException(422, "This Office file is invalid or damaged.") from exc
    else:
        raise HTTPException(415, f"Format {ext or '(no extension)'} is not supported for format-preserving compression yet.")
    if len(out) >= target_bytes:
        target_label = "500 KB" if target_mb == 0.5 else f"{target_mb:g} MB"
        raise HTTPException(422, f"Best-effort compression produced {len(out) / 1048576:.2f} MB, which is still not under the selected {target_label} target. No file was returned.")
    headers = {
        "X-Output-Filename": name,
        "X-Output-Size": str(len(out)),
        "Content-Disposition": f'attachment; filename="{name}"',
        "Cache-Control": "no-store",
    }
    media = {
        ".pdf": "application/pdf", ".mp3": "audio/mpeg", ".mp4": "video/mp4", ".m4v": "video/x-m4v",
        ".mov": "video/quicktime", ".mkv": "video/x-matroska", ".webm": "video/webm", ".avi": "video/x-msvideo",
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".png": "image/png", ".webp": "image/webp", ".bmp": "image/bmp",
        ".tif": "image/tiff", ".tiff": "image/tiff",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }.get(ext, "application/octet-stream")
    return Response(content=out, media_type=media, headers=headers)