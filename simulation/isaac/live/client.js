const canvas = document.querySelector('#view');
const ctx = canvas.getContext('2d');
const state = document.querySelector('#state');
const stats = document.querySelector('#stats');
let seq = -1, shown = 0, started = performance.now(), lastShown = 0;
let displayedHz = 0, frameAge = null, error = '等待首帧';

function headerEnd(bytes) {
  for (let i = 0; i + 3 < bytes.length; i++) {
    if (bytes[i] === 13 && bytes[i+1] === 10 && bytes[i+2] === 13 && bytes[i+3] === 10) return i;
  }
  return -1;
}

async function stream() {
  while (true) {
    try {
      const response = await fetch('/stream', {cache: 'no-store'});
      if (!response.ok) throw Error('画面连接异常');
      const reader = response.body.getReader();
      let pending = new Uint8Array(0);
      while (true) {
        const chunk = await reader.read();
        if (chunk.done) throw Error('画面连接断开');
        if (pending.length + chunk.value.length > 4*1024*1024) throw Error('画面缓冲异常');
        const joined = new Uint8Array(pending.length + chunk.value.length);
        joined.set(pending); joined.set(chunk.value, pending.length); pending = joined;
        let latest = null;
        while (true) {
          const end = headerEnd(pending);
          if (end < 0) break;
          const headers = new TextDecoder().decode(pending.subarray(0, end));
          const length = Number(/Content-Length:\s*(\d+)/i.exec(headers)?.[1]);
          if (!length || length > 1024*1024 || end > 4096) throw Error('画面消息无效');
          const body = end + 4;
          if (pending.length < body + length + 2) break;
          latest = {data: pending.slice(body, body+length),
            seq: Number(/X-Frame-Seq:\s*(\d+)/i.exec(headers)?.[1]),
            age: Number(/X-Frame-Age-Ms:\s*([\d.]+)/i.exec(headers)?.[1])};
          pending = pending.slice(body + length + 2);
        }
        // If decoding fell behind, draw only the newest complete frame from this read.
        if (latest && latest.seq > seq) {
          const bitmap = await createImageBitmap(new Blob([latest.data], {type: 'image/jpeg'}));
          if (canvas.width !== bitmap.width || canvas.height !== bitmap.height) {
            canvas.width = bitmap.width; canvas.height = bitmap.height;
          }
          ctx.drawImage(bitmap, 0, 0); bitmap.close();
          seq = latest.seq; frameAge = latest.age; shown++; lastShown = performance.now(); error = '';
        }
      }
    } catch (e) {
      error = e.message;
      state.textContent = '画面断开 / STALE：' + error;
      await new Promise(r => setTimeout(r, 500));
    }
  }
}

async function statusLoop() {
  try {
    const begin = performance.now();
    const status = await (await fetch('/status', {cache:'no-store', signal:AbortSignal.timeout(2500)})).json();
    const stalled = performance.now() - lastShown > 1000;
    state.textContent = (stalled ? '画面 STALE · ' : '') + status.control + (error ? ' · ' + error : '');
    stats.textContent = JSON.stringify({客户端绘制FPS:+displayedHz.toFixed(1), 画面序号:seq,
      服务端提交至发送帧龄ms:frameAge, 状态请求往返ms:+(performance.now()-begin).toFixed(1), 服务端:status}, null, 2);
  } catch(e) { state.textContent = '连接异常 / STALE：' + e.message; }
  setTimeout(statusLoop, 1000);
}

setInterval(() => {
  const now = performance.now();
  displayedHz = shown*1000/(now-started); shown=0; started=now;
  fetch('/client', {method:'POST', headers:{'Content-Type':'application/json'},
    body:JSON.stringify({display_hz:displayedHz, seq:seq})}).catch(() => {});
}, 2000);
stream(); statusLoop();
