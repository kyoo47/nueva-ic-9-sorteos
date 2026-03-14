async function loadLatest(){ 
  try {
    const r = await fetch('./latest.json?t=' + Date.now(), { cache: 'no-store' });
    if (!r.ok) return;                      // ignore until file exists
    const data = await r.json();
    if (resultIsDisplayable(data)) {
      upsertBotResultFromLatest(data);      // put numbers into the draw box
    }
  } catch (_) { /* ignore */ }
}
loadLatest();
setInterval(loadLatest, 15000);