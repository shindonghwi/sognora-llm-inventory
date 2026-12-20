"""Serve a private local review of explicitly selected ad exports with seeking."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from html import escape
from pathlib import Path
import re
import json
import math
import subprocess
import tempfile


PAGE = """<!doctype html><html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title><style>
*{box-sizing:border-box}body{margin:0;background:#171715;color:#fff9ee;font:16px/1.5 system-ui;word-break:keep-all}
main{max-width:1350px;margin:auto;padding:28px 4vw}small{color:#ffc270;letter-spacing:.09em;font-weight:bold}
h1{font-size:clamp(23px,3vw,38px);letter-spacing:-.045em;margin:4px 0 22px}
section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(208px,100%),1fr));gap:22px}
video{background:black;display:block;width:100%;max-height:68vh;object-fit:contain;border-radius:14px}
article{min-width:0}article.wide{grid-column:1/-1;width:100%;max-width:980px;margin:auto}header,footer{display:flex;align-items:center;justify-content:space-between;gap:8px}
header{margin-bottom:10px}b{font-size:18px}span,a{color:#dfd4bd;font-size:14px}
footer{margin-top:12px}button{background:#ffe1ac;border:none;border-radius:30px;padding:9px 16px;color:#332416;font:inherit;font-weight:700;cursor:pointer}
button:hover{background:white}p{color:#ccc3b0;font-size:14px}
nav{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:16px}
input,select{background:#2b2b26;color:inherit;border:1px solid #777;border-radius:7px;padding:6px;font:inherit}
input{width:7em}article label{display:block;margin-top:10px}
section.compare article{grid-column:auto;max-width:none}
</style>
<main><small>광고 영상　 /　로컬 검토</small><h1>__TITLE__</h1>
<section>__CARDS__</section>
<p id="status" role="status">영상별로 재생하거나 소리를 끄고 화면을 확인하세요.</p></main>
<script>
const videos=[...document.querySelectorAll('video')];
let comparing=false;
let stopGroup=()=>{};
videos.forEach(v=>{
 v.onplay=()=>{if(!comparing)videos.forEach(o=>{if(o!==v)o.pause()})};
 v.parentNode.querySelector('button').onclick=()=>{stopGroup();v.currentTime=0;v.play()};
});
if(videos.length>1){
 const nav=document.createElement('nav'), section=document.querySelector('section');
 section.before(nav);
 nav.innerHTML='<button>지정 시점부터 같이 재생</button><button id="stop">모두 정지</button><label>소리 <select><option value="-1">무음</option></select></label>';
 const sound=nav.querySelector('select'), statusLine=document.querySelector('#status');
 const starts=videos.map((v,i)=>{
   sound.add(new Option(v.parentNode.querySelector('b').textContent,i));
   const label=document.createElement('label');
   label.innerHTML='비교 시작 <input type="number" min="0" step="any"> 초';
   const input=label.querySelector('input');
   input.value=v.dataset.start||0;
   v.parentNode.append(label);
   v.onpause=()=>{if(comparing && v.paused)stopGroup()};
   return input;
 });
 let offsets=[],session=0,previous=[];
 const mix=()=>videos.forEach((v,i)=>{v.muted=Number(sound.value)!==i});
 sound.onchange=()=>{if(comparing)mix()};
 stopGroup=()=>{
   if(!comparing)return;
   comparing=false;session++;
   videos.forEach((v,i)=>{v.pause();v.muted=previous[i].muted;v.playbackRate=previous[i].rate});
   statusLine.textContent='동시 재생을 멈췄습니다.';
 };
 nav.querySelector('#stop').onclick=()=>{stopGroup();videos.forEach(v=>v.pause())};
 nav.querySelector('button').onclick=async()=>{
   stopGroup();
   offsets=starts.map(input=>input.valueAsNumber);
   for(const [i,v] of videos.entries()){
     if(!Number.isFinite(v.duration)||!(offsets[i]>=0 && offsets[i]<v.duration)){
       statusLine.textContent='영상 로딩과 시작 시각을 확인하세요.';
       starts[i].focus();return;
     }
   }
   previous=videos.map(v=>({muted:v.muted,rate:v.playbackRate}));
   const active=++session;
   comparing=true;mix();section.classList.add('compare');
   statusLine.textContent='같이 재생 중입니다. 한 편이 멈추거나 끝나면 모두 정지합니다.';
   try{
     await Promise.all(videos.map((v,i)=>{v.playbackRate=1;v.currentTime=offsets[i];return v.play()}));
   }catch{
     if(active===session){stopGroup();statusLine.textContent='재생할 수 없는 영상이 있습니다.'}
   }
 };
 setInterval(()=>{
   if(!comparing||videos.some(v=>v.seeking||v.readyState<3))return;
   const times=videos.map((v,i)=>v.currentTime-offsets[i]);
   const min=Math.max(0,Math.min(...times));
   videos.forEach((v,i)=>{if(Math.abs(times[i]-min)>0.12)v.currentTime=offsets[i]+min});
 },300);
}
</script></html>"""


def make_handler(html, files):
    class Handler(BaseHTTPRequestHandler):
        def do_HEAD(self):
            self.respond(False)

        def do_GET(self):
            self.respond(True)

        def respond(self, send):
            if self.path == "/":
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                if send:
                    self.wfile.write(html)
                return
            if self.path not in files:
                return self.send_error(404)
            file = files[self.path]
            size = file.stat().st_size
            match = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
            lo, hi = 0, size-1
            if match:
                lo = int(match[1])
                if match[2]:
                    hi = min(hi, int(match[2]))
                if lo > hi:
                    return self.send_error(416)
            self.send_response(206 if match else 200)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Type", "video/mp4" if file.suffix == ".mp4" else "image/jpeg")
            self.send_header("Content-Length", str(hi-lo+1))
            if match:
                self.send_header("Content-Range", f"bytes {lo}-{hi}/{size}")
            self.end_headers()
            if send:
                with file.open("rb") as stream:
                    stream.seek(lo)
                    try:
                        while stream.tell() <= hi:
                            data = stream.read(min(65536, hi-stream.tell()+1))
                            if not data:
                                break
                            self.wfile.write(data)
                    except (BrokenPipeError, ConnectionResetError):
                        pass
    return Handler


def serve(args, tmp):
    files, cards = {}, []
    if args.align is not None and (len(args.clip) < 2 or len(args.align) != len(args.clip)):
        raise ValueError("Provide one --align time per clip, with at least two clips")
    for i, item in enumerate(args.clip, 1):
        label, name = item.split("=", 1)
        path = Path(name).resolve(strict=True)
        if path.suffix != ".mp4" or not path.is_file():
            raise ValueError("Expected an MP4 export")
        info = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-select_streams",
            "v:0", "-show_entries", "stream=width,height:format=duration", "-of", "json", path]))
        video = info["streams"][0]
        w, h = video["width"], video["height"]
        seconds = float(info["format"]["duration"])
        start = args.align[i-1] if args.align else 0
        if not math.isfinite(start) or not 0 <= start < seconds:
            raise ValueError(f"Invalid start time for clip {i} ({seconds}s)")
        layout = "wide" if w > h else "portrait"
        jpg = tmp/f"{i}.jpg"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", str(min(0.9,seconds/5)), "-i", path, "-frames:v", "1",
                        "-vf", "scale=540:-2", "-q:v", "2", jpg], check=True)
        files[f"/{i}.mp4"], files[f"/{i}.jpg"] = path, jpg
        cards.append(f'<article class="{layout}"><header><b>{escape(label)}</b><span>{seconds:.2f}초</span></header>'
                     f'<video data-start="{start}" style="aspect-ratio:{w}/{h}" controls playsinline preload="metadata" src="/{i}.mp4" poster="/{i}.jpg"></video>'
                     f'<footer><button>처음부터 재생</button><a download="{escape(path.name)}" href="/{i}.mp4">MP4 저장 ↓</a></footer></article>')
    html = PAGE.replace("__TITLE__", escape(args.title)).replace("__CARDS__", "".join(cards))
    with ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(html.encode(), files)) as server:
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--title", required=True)
    parser.add_argument("--clip", action="append", required=True, metavar="LABEL=PATH")
    parser.add_argument("--align", type=float, nargs="+", metavar="SECONDS",
                        help="Comparison start times in clip order")
    with tempfile.TemporaryDirectory() as folder:
        serve(parser.parse_args(), Path(folder))
