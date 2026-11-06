"""Local read-only dashboard for the thumb IK experiment."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAGE = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>SG100 拇指 IK 试验</title>
<style>body{font:15px system-ui;background:#101820;color:#e6f1f6;margin:28px}main{max-width:1150px;margin:auto}
p{color:#b9ccd7;line-height:1.8}.cards{display:flex;gap:15px;flex-wrap:wrap}.card{background:#1c2c38;padding:18px;border-radius:10px;min-width:180px}.card strong{display:block;font-size:24px;margin-top:8px}
table{width:100%;border-collapse:collapse;margin:18px 0;background:#192934}th,td{padding:11px;text-align:right;border-bottom:1px solid #354b59}th:first-child,td:first-child{text-align:left}td{font-variant-numeric:tabular-nums}#status{color:#8de7c1}.scroll{overflow:auto}</style>
<main><h1>SG100 拇指位置 IK 试验</h1><p id="status">等待数据…</p><p id="counts"></p>
<div class="cards"><div class="card">当前目标模式<strong id="mode">—</strong></div><div class="card">IK 解的拟合误差 · mm<strong id="fit">—</strong></div><div class="card">仿真实际位置误差 · mm<strong id="error">—</strong></div></div>
<h2>自碰撞保护</h2><p id="collision">等待状态…</p>
<h2>骨架传输</h2><p id="wire"></p><p>帧号缺口：接收期间跳过的发送帧号数，可能来自丢包或乱序；不包含发送端主动合并的旧帧。起始帧之前未收到的包不计入。回调帧号与发送帧号不同是正常现象。</p>
<p id="detail"></p><p id="dist"></p>
<h2>卡顿诊断 · 最近 1 秒及本次累计</h2>
<div class="scroll"><table><thead><tr><th>指标</th><th>数值</th></tr></thead><tbody id="diagnostics"></tbody></table></div>
<p id="diagpath"></p><p>IK 耗时是求解用时，主循环间隔包含上一轮计算、显示和等待；接收年龄是本地收到最新有效包后的时间，并非 Windows→WSL 单程延迟。卡顿时可在仿真窗口按 M 标记，记录为 USER_MARK；标记通常晚于实际卡顿发生时刻。</p>
<p id="diagevents"></p>
<h2>SG100 拇指尖位置 · mm</h2><div class="scroll"><table><thead><tr><th>位置</th><th>X</th><th>Y</th><th>Z</th></tr></thead><tbody id="positions"></tbody></table></div>
<h2>下发目标与仿真实际角度 · °</h2><div class="scroll"><table><thead><tr><th>关节</th><th>target 目标 °</th><th>actual 实际 °</th></tr></thead><tbody id="joints"></tbody></table></div>
<p>黄色球：IK 目标；绿色球：模型拇指尖估计点。指尖点根据网格末端估计，尚未标定真实接触面。<br>
拟合误差大表示当前模型／限位／目标对应下难以到达；实际误差还包括执行器跟随、速度限制和碰撞目标裁剪。黄色球可能位于碰撞区域，不代表关节应继续追过去。<br>
只替换三个拇指关节，其他手指沿用原角度规则。不采集零点或张开／握拳端点。<br>
两路数据断流、时间戳相差超过 100 ms 或暂停时保持最后目标。仿真窗口按 P 暂停／恢复。</p></main>
<script>
const f=x=>x===null||x===undefined?'—':Number(x).toFixed(2);
const names={index:'食指',middle:'中指',ring:'无名指'};
function table(id,rows){const b=document.getElementById(id);b.replaceChildren();for(const cells of rows){const tr=document.createElement('tr');for(const v of cells){const td=document.createElement('td');td.textContent=v;tr.append(td)}b.append(tr)}}
async function refresh(){try{
 const r=await fetch('/state',{cache:'no-store'});if(!r.ok)throw Error(r.status);const s=await r.json();const k=s.ik;
 document.getElementById('status').textContent=s.status;
 const c=s.collision;
 document.getElementById('collision').textContent=c?`目标检查 ${c.limited?'正在阻挡':'允许移动'} · 累计阻挡 ${c.blocked_updates} 次 · 接触 ${c.contacts} · MuJoCo 碰撞对最大穿透 ${f(c.penetration_mm)} mm · 拇指—掌查表 ${c.thumb_palm_map?(c.thumb_palm_sampled_clear?"实际姿态在采样安全区":"实际姿态靠近或进入采样禁区"):"未启用"} · 检查耗时 ${f(c.guard_ms)} ms · 最近阻挡对 ${c.last_pair||'无'}`:'自碰撞保护未启用（检查模式或旧程序）';
 document.getElementById('counts').textContent=`角度包 ${s.angle_packets??0} · 骨架包 ${s.skeleton_packets??0} · 骨架拒绝 ${s.skeleton_rejected??0} · 两路时间差 ${f(s.pair_difference_ms)} ms`;
 const w=s.transport||{};
 document.getElementById('wire').textContent=`格式 ${w.format??'—'} · 每包 ${w.payload_bytes??0} 字节 · 发送帧号 ${w.sequence??'—'} · 回调帧号 ${w.callback_seq??'—'} · 帧号缺口 ${w.sequence_gaps??0} · 重复/乱序 ${w.out_of_order??0} · 发送端重启 ${w.sender_restarts??0}`;
 document.getElementById('mode').textContent=k?(k.pinch_weight>.01?'对指／'+names[k.pinch_finger]:'自由跟随'):'—';
 document.getElementById('fit').textContent=f(k?.fit_error_mm);document.getElementById('error').textContent=f(s.actual_error_mm);
 document.getElementById('detail').textContent=k?`位置尺度 ${f(k.scale)} · 捏合权重 ${f(k.pinch_weight)} · 上次求解 ${f(s.solve_ms)} ms`+(k.fit_error_mm>15?' · 当前目标拟合误差较大，请观察可达范围':''):'';
 document.getElementById('dist').textContent=k?Object.entries(k.source_distances_mm).map(([n,d])=>`MANUS 拇指—${names[n]} ${f(d)} mm`).join('　'):'';
 const d=s.diagnostics,l=d?.latest||{},mx=d?.phase_max_ms_1s||{};
 table('diagnostics',d?[
  ['IK 最近 1 秒：次数 / P95 / 最大',`${d.ik_count_1s} / ${f(d.ik_p95_ms_1s)} / ${f(d.ik_max_ms_1s)} ms`],
  ['IK 超过更新预算的次数（累计）',`${d.ik_over_budget_total}（预算 ${f(d.ik_budget_ms)} ms）`],
  ['主循环最大间隔：最近 1 秒 / 累计',`${f(d.loop_max_ms_1s)} / ${f(d.loop_max_ms_total)} ms`],
  ['UNSYNCED 进入次数 / 持续时间（累计）',`${d.unsynced_entries_total} / ${f(d.unsynced_seconds_total)} s`],
  ['最近 1 秒是否出现 UNSYNCED',d.unsynced_seen_1s?'是':'否'],
  ['角度 / 骨架的本地接收年龄',`${f(l.angle_receive_age_ms)} / ${f(l.skeleton_receive_age_ms)} ms`],
  ['近 1 秒各环节最大：角度读取 / 骨架读取 / 仿真 / 窗口同步',`${f(mx.angle_poll_ms)} / ${f(mx.skeleton_poll_ms)} / ${f(mx.sim_ms)} / ${f(mx.viewer_ms)} ms`],
  ['最近 1 秒拇指限速生效比例',d.speed_limited_fraction_1s===null?'—':f(d.speed_limited_fraction_1s*100)+' %'],
  ['仿真因 50 ms 时间步截断而未推进的累计时间',f(d.sim_time_clipped_ms_total)+' ms']
 ]:[]);
 document.getElementById('diagpath').textContent=d?.csv_path?'诊断 CSV：'+d.csv_path:'诊断 CSV 未启用';
 document.getElementById('diagevents').textContent=d?'最近事件：'+d.events.slice(-8).map(e=>`${f(e.t)} s ${e.text}`).join('；'):'';
 table('positions',[['IK 目标',...(k?k.target_m.map(x=>f(x*1000)):['—','—','—'])],['仿真实际',...(s.actual_tip_m?s.actual_tip_m.map(x=>f(x*1000)):['—','—','—'])]]);
 table('joints',(s.joints||[]).map(j=>[j.name,f(j.target_deg),f(j.actual_deg)]));
}catch(e){document.getElementById('status').textContent='监视服务连接断开 · 显示为旧数据'}setTimeout(refresh,200)}refresh();
</script></html>'''


class IKDashboard:
    def __init__(self, port):
        self.payload = json.dumps(dict(status='等待角度与骨架数据', ik=None)).encode()
        monitor = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == '/':
                    payload, kind = PAGE.encode(), 'text/html; charset=utf-8'
                elif self.path == '/state':
                    payload, kind = monitor.payload, 'application/json; charset=utf-8'
                else:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header('Content-Type', kind)
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Content-Length', str(len(payload)))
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

    def update(self, snapshot):
        self.payload = json.dumps(snapshot, allow_nan=False).encode()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)
