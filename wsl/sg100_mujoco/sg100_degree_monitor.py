"""Read-only, localhost degree monitor for the existing MuJoCo controller."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np


def make_snapshot(model, data, mapper, command, values, status, accepted, rejected, packet=None):
    rows = []
    for item in mapper.entries:
        fixed = 'channels' not in item
        raw = None if fixed or values is None else mapper.feature(values, item)
        mapped = (float(item['spec']['fixed_deg']) if fixed else
                  None if raw is None else mapper.mapped_degrees(raw, item, values))
        low, high = np.rad2deg([item['lo'], item['hi']])
        rows.append(dict(
            joint=item['name'], channels='fixed' if fixed else ', '.join(map(str, item['channels'])),
            input=raw, mapped=mapped, target=float(np.rad2deg(command[item['aid']])),
            actual=float(np.rad2deg(data.qpos[model.jnt_qposadr[item['jid']]])),
            low=float(low), high=float(high),
            limited=bool(mapped is not None and (mapped < low - 1e-6 or mapped > high + 1e-6)),
        ))
    return dict(status=status, accepted=accepted, rejected=rejected, rows=rows,
                manus_data_deg=[] if packet is None else list(packet['data']),
                source_timestamp_ns=None if packet is None or packet.get('timestamp_ns') is None
                else str(packet['timestamp_ns']),
                glove_id=None if packet is None else packet.get('id'))


PAGE = '''<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>SG100 · 关节角度监视</title>
<style>
body{font:15px system-ui,sans-serif;background:#101820;color:#e9f0f4;margin:32px}
main{max-width:1200px;margin:auto}h1{font-size:25px;margin-bottom:8px}
p{color:#afc0ce;line-height:1.7}.bar{display:flex;gap:22px;align-items:center;flex-wrap:wrap;margin:24px 0}
#state{background:#273a4b;border-radius:8px;padding:8px 14px}.live{color:#70e0b8}
.wrap{overflow-x:auto}table{border-collapse:collapse;width:100%;white-space:nowrap;background:#182530}
th,td{padding:12px 14px;text-align:right;border-bottom:1px solid #30404c}
th{color:#a9bdcb;font-size:13px}th:first-child,td:first-child{text-align:left}
td{font-variant-numeric:tabular-nums}td:nth-child(5),td:nth-child(6){font-weight:650;color:#8dd5ff}
tr.limit{background:#483720}.flag{color:#ffce79}footer{color:#afc0ce;font-size:13px;margin-top:20px;line-height:1.8}
</style><main><h1>SG100 关节角度监视 <small>全部单位：°</small></h1>
<p>MANUS 输入 → 方向与增益 → 限位后的目标 → 仿真实际位置</p>
<div class="bar"><strong id="state">连接中…</strong><span id="count"></span><span>只读 · 每 0.2 秒刷新</span></div>
<h2>MANUS 原始角度 · °</h2><p id="source">等待原始数据…</p>
<p>直接显示收到的 data 数组，未经取负、放大或平均，也不主动截断小数。通道从 0 开始。左右手为数组定义，不代表已连接两只手；未收到的通道显示 —。拇指列名沿用 SDK 命名。</p>
<div class="wrap"><table><thead><tr><th>手／手指</th><th>MCP Spread</th><th>MCP Stretch</th><th>PIP Stretch</th><th>DIP Stretch</th></tr></thead><tbody id="rawrows"></tbody></table></div>
<h2>SG100 控制与实际角度 · °</h2>
<div class="wrap"><table><thead><tr><th>关节</th><th>通道索引</th><th>input 输入 °</th><th>mapped 映射 °</th><th>target 目标 °</th><th>actual 实际 °</th><th>限位 °</th><th>提示</th></tr></thead><tbody id="rows"></tbody></table></div>
<footer>通道从 0 开始；多个通道按现有配置加权。固定关节没有手套输入。<br>
暂停或断流时保留最后目标；input 和 mapped 在断流时显示最后收到的数据。LIMIT 表示当前映射请求超出限位。<br>
此面板只显示角度；MuJoCo 原生 Joint / Control 仍使用弧度。暂停／恢复请在仿真窗口按 P。</footer></main>
<script>
const f=x=>x===null?'—':x.toFixed(1);
const labels={'LIVE':'实时接收','PAUSED':'已暂停','WAITING / STALE: holding last target':'等待数据／断流 · 保持目标'};
let last=0;
async function refresh(){
 try{
  const r=await fetch('/state',{cache:'no-store'});if(!r.ok)throw Error(r.status);
  const s=await r.json();last=Date.now();
  document.querySelector('#state').textContent=labels[s.status]||s.status;
  document.querySelector('#state').className=s.status==='LIVE'?'live':'';
  document.querySelector('#count').textContent=`有效数据包 ${s.accepted} · 拒绝 ${s.rejected}`;
  const raw=s.manus_data_deg||[];
  document.querySelector('#source').textContent=`手套 ID：${s.glove_id??'—'} · Windows 回调时间戳 ns：${s.source_timestamp_ns??'—'} · 收到 ${raw.length} 项`;
  const rawbody=document.querySelector('#rawrows');rawbody.replaceChildren();
  const fingers=['拇指','食指','中指','无名指','小指'];
  for(let hand=0;hand<2;hand++)for(let finger=0;finger<5;finger++){
   const tr=document.createElement('tr');
   const label=document.createElement('td');label.textContent=(hand===0?'左手／':'右手／')+fingers[finger];tr.append(label);
   for(let joint=0;joint<4;joint++){
    const i=hand*20+finger*4+joint;const td=document.createElement('td');
    td.textContent=`[${i}] ${i<raw.length?String(raw[i]):'—'}`;tr.append(td);
   }rawbody.append(tr);
  }
  const body=document.querySelector('#rows');body.replaceChildren();
  for(const row of s.rows){
   const tr=document.createElement('tr');if(row.limited)tr.className='limit';
   for(const cell of [row.joint,row.channels,f(row.input),f(row.mapped),f(row.target),f(row.actual),`${f(row.low)} ~ ${f(row.high)}`,row.limited?'LIMIT':row.channels==='fixed'?'固定':'']){
    const td=document.createElement('td');td.textContent=cell;tr.append(td);
   }body.append(tr);
  }
 }catch(e){document.querySelector('#state').textContent='监视连接断开 · 表格为旧数据';document.querySelector('#state').className='';}
 setTimeout(refresh,200);
}refresh();
</script></html>'''


class DegreeMonitor:
    def __init__(self, port=8765):
        self.payload = b'{"status":"Waiting","accepted":0,"rejected":0,"rows":[]}'
        monitor = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == '/state':
                    payload, content_type = monitor.payload, 'application/json; charset=utf-8'
                elif self.path == '/':
                    payload, content_type = PAGE.encode('utf-8'), 'text/html; charset=utf-8'
                else:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header('Content-Type', content_type)
                self.send_header('Content-Length', str(len(payload)))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                try:
                    self.wfile.write(payload)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f'http://localhost:{self.server.server_port}/'

    def update(self, snapshot):
        # Encode on the simulation thread; HTTP readers see one complete frame
        # and never access mutable MuJoCo arrays.
        self.payload = json.dumps(snapshot, allow_nan=False).encode('utf-8')

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
