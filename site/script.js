// ================================================================
//  INSTANT CASH  —  script.js  v4
//  U-Shape 7 boxes · No state banner · Urgent countdown
// ================================================================

// Global state
let numberBoxes      = []
let stateResults     = []   // kept for bot fetch compatibility — never displayed
let isDropdownOpen   = false
let processedDrawIds = new Set()

// Time options 10:00 AM – 10:00 PM
const timeOptions = []
for (let h = 10; h <= 22; h++) {
  const dh   = h > 12 ? h - 12 : h
  const ampm = h >= 12 ? "PM" : "AM"
  timeOptions.push(`${dh}:00 ${ampm}`)
  if (h < 22) timeOptions.push(`${dh}:30 ${ampm}`)
}

// Yesterday draw times
const yesterdayDrawTimes = [
  "10:00 PM","9:30 PM","9:00 PM","8:30 PM","8:00 PM",
  "7:30 PM","7:00 PM","6:30 PM","6:00 PM","5:30 PM","5:00 PM","4:30 PM",
]

// U-shape slot map: index 0 = newest (master/live, centre-bottom)
// Layout:
//   [3]  [void]  [4]
//   [2]  [void]  [5]
//   [1]  [ 0★ ]  [6]
const U_POS   = ['ic-pos-0','ic-pos-1','ic-pos-2','ic-pos-3','ic-pos-4','ic-pos-5','ic-pos-6']
const MAX_BOX = 7

// ── INIT ──────────────────────────────────────────────────────
document.addEventListener("DOMContentLoaded", () => {
  populateTimeSelect()
  bindEvents()
  updateDateTime()
  updateCountdown()
  setInterval(updateDateTime, 1000)
  setInterval(updateCountdown, 1000)
})

function populateTimeSelect() {
  const sel = document.getElementById("selectedTime")
  timeOptions.forEach(t => {
    const o = document.createElement("option")
    o.value = o.textContent = t
    sel.appendChild(o)
  })
}

function bindEvents() {
  document.getElementById("menuButton").addEventListener("click", toggleDropdown)
  document.getElementById("addNumbersBtn").addEventListener("click", handleAddNumbers)
  document.getElementById("yesterdayBtn").addEventListener("click", showYesterdayPopup)
  document.getElementById("resetBtn").addEventListener("click", showResetDialog)
  document.getElementById("cancelBtn").addEventListener("click", closeDropdown)

  // Enter-key navigation through inputs
  const ids = ["pick2Input","pick3Input","pick4Input","pick5Input"]
  ids.forEach((id, i) => {
    document.getElementById(id).addEventListener("keydown", e => {
      if (e.key !== "Enter") return
      e.preventDefault()
      if (i < ids.length - 1) document.getElementById(ids[i+1]).focus()
      else handleAddNumbers()
    })
  })

  document.getElementById("confirmResetBtn").addEventListener("click", confirmReset)
  document.getElementById("cancelResetBtn").addEventListener("click", hideResetDialog)
  document.getElementById("addYesterdayBtn").addEventListener("click", handleAddYesterdayNumbers)
  document.getElementById("cancelYesterdayBtn").addEventListener("click", hideYesterdayPopup)

  document.addEventListener("click", e => {
    if (!e.target.closest(".ic-menu-wrap")) closeDropdown()
  })
}

// ── CLOCK & COUNTDOWN ─────────────────────────────────────────
function updateDateTime() {
  const ny = nyNow()
  document.getElementById("currentTime").textContent =
    `📅 ${ny.toLocaleDateString("en-US",{month:"numeric",day:"numeric",year:"numeric"})} ⏰ ${ny.toLocaleTimeString("en-US",{hour:"numeric",minute:"2-digit",second:"2-digit",hour12:true})}`
}

function updateCountdown() {
  const ny  = nyNow()
  const h   = ny.getHours()
  const min = ny.getMinutes()
  let secs  = 0

  if (h >= 10 && h < 22) {
    const next = new Date(ny)
    if (min < 30) next.setMinutes(30,0,0)
    else          next.setHours(h+1,0,0,0)
    if (next.getHours() > 22 || (next.getHours()===22 && next.getMinutes()>0)) next.setHours(22,0,0,0)
    secs = Math.max(0, Math.floor((next - ny) / 1000))
  } else if (h===22 && min===0) {
    secs = 0
  } else {
    const next10 = new Date(ny)
    if (h >= 22) next10.setDate(next10.getDate()+1)
    next10.setHours(10,0,0,0)
    secs = Math.max(0, Math.floor((next10 - ny) / 1000))
  }

  document.getElementById("hours").textContent   = String(Math.floor(secs/3600)).padStart(2,"0")
  document.getElementById("minutes").textContent = String(Math.floor((secs%3600)/60)).padStart(2,"0")
  document.getElementById("seconds").textContent = String(secs%60).padStart(2,"0")

  // Urgent flash: < 60 s remaining before next draw
  document.getElementById("countdown")
    .classList.toggle("urgent", secs > 0 && secs < 60)
}

// ── DROPDOWN ──────────────────────────────────────────────────
function toggleDropdown() {
  isDropdownOpen = !isDropdownOpen
  document.getElementById("dropdownMenu").style.display = isDropdownOpen ? "block" : "none"
}
function closeDropdown() {
  isDropdownOpen = false
  document.getElementById("dropdownMenu").style.display = "none"
}

// ── ADD NUMBERS ───────────────────────────────────────────────
function handleAddNumbers() {
  const p2   = document.getElementById("pick2Input").value.trim()
  const p3   = document.getElementById("pick3Input").value.trim()
  const p4   = document.getElementById("pick4Input").value.trim()
  const p5   = document.getElementById("pick5Input").value.trim()
  const time = document.getElementById("selectedTime").value

  if (p2 && p2.length!==2) { alert("Pick 2 must be 2 digits"); return }
  if (p3 && p3.length!==3) { alert("Pick 3 must be 3 digits"); return }
  if (p4 && p4.length!==4) { alert("Pick 4 must be 4 digits"); return }
  if (p5 && p5.length!==5) { alert("Pick 5 must be 5 digits"); return }
  if (!p2&&!p3&&!p4&&!p5)  { alert("Enter at least one pick");  return }
  if (!time)                 { alert("Select a draw time");       return }

  const ny  = nyNow()
  numberBoxes.unshift({
    id: Date.now().toString(),
    date: ny.toLocaleDateString("en-US",{month:"short",day:"numeric",year:"numeric"}),
    time,
    pick2: digits(p2), pick3: digits(p3), pick4: digits(p4), pick5: digits(p5),
    isYesterday: false,
  })

  renderBoxes()
  clearForm()
  closeDropdown()
}

function clearForm() {
  ["pick2Input","pick3Input","pick4Input","pick5Input"].forEach(id => { document.getElementById(id).value="" })
  document.getElementById("selectedTime").value=""
}

// ── RENDER  (U-SHAPE) ─────────────────────────────────────────
function renderBoxes() {
  const grid  = document.getElementById("numbersGrid")
  const empty = document.getElementById("emptyState")

  if (numberBoxes.length === 0) {
    empty.classList.add("show")
    grid.innerHTML = ""
    return
  }
  empty.classList.remove("show")
  grid.innerHTML = ""

  // Sort newest-first, limit to 7
  const sorted  = [...numberBoxes].sort(sortDraws).reverse()
  const visible = sorted.slice(0, MAX_BOX)

  // Insert the two void spacer divs for the U interior
  const v1 = document.createElement("div"); v1.className = "ic-void"; grid.appendChild(v1)
  // (v2 is handled by grid-area:void spanning 2 rows automatically via the css grid-template-areas)
  // Actually we need only one void element but it spans rows 1&2 — achieved via grid-row-span in CSS
  // Let's just insert a single element and let it span via CSS

  visible.forEach((box, i) => {
    const posClass = U_POS[i]
    const isLive   = i === 0

    const el = document.createElement("div")
    el.className = ["ic-box", posClass, isLive ? "ic-box--live" : "", box.isYesterday ? "ic-box--yest" : ""].filter(Boolean).join(" ")

    let rows = ""
    if (box.pick2.length) rows += row("P2", box.pick2)
    if (box.pick3.length) rows += row("P3", box.pick3)
    if (box.pick4.length) rows += row("P4", box.pick4)
    if (box.pick5.length) rows += row("P5", box.pick5)

    el.innerHTML = `
      ${box.isYesterday ? '<div class="ic-yest-tag">Yesterday</div>' : ""}
      ${isLive          ? '<div class="ic-live-badge">LIVE</div>'     : ""}
      <div class="ic-box-head">
        <span>📅 ${box.date}</span>
        <span>⏰ ${box.time}</span>
      </div>
      <div class="ic-box-body">${rows}</div>`

    grid.appendChild(el)
  })
}

function row(label, arr) {
  const balls = arr.map(n => `<div class="ic-ball">${n}</div>`).join("")
  return `<div class="ic-row"><span class="ic-clover">🍀</span><span class="ic-pick-lbl">${label}</span>${balls}</div>`
}

// ── YESTERDAY POPUP ───────────────────────────────────────────
function showYesterdayPopup() {
  const content = document.getElementById("yesterdayContent")
  content.innerHTML = ""

  yesterdayDrawTimes.forEach(time => {
    const sec = document.createElement("div")
    sec.className = "ic-yday-section"
    sec.dataset.time = time
    sec.innerHTML = `
      <div class="ic-yday-time">${time}</div>
      <div class="ic-yday-inputs">
        <div><label>P2</label><input type="text" maxlength="2" placeholder="12"    data-pick="pick2"></div>
        <div><label>P3</label><input type="text" maxlength="3" placeholder="123"   data-pick="pick3"></div>
        <div><label>P4</label><input type="text" maxlength="4" placeholder="1234"  data-pick="pick4"></div>
        <div><label>P5</label><input type="text" maxlength="5" placeholder="12345" data-pick="pick5"></div>
      </div>`
    content.appendChild(sec)
  })

  document.getElementById("yesterdayOverlay").style.display = "flex"
  closeDropdown()
}

function hideYesterdayPopup() { document.getElementById("yesterdayOverlay").style.display = "none" }

function handleAddYesterdayNumbers() {
  const yest = new Date(); yest.setDate(yest.getDate()-1)

  yesterdayDrawTimes.forEach(time => {
    const sec    = document.querySelector(`[data-time="${time}"]`)
    const inputs = sec.querySelectorAll("input")
    const vals   = [...inputs].map(i => i.value.trim())
    if (vals.some(v => v)) {
      numberBoxes.push({
        id: `y-${time}-${Date.now()}`,
        date: yest.toLocaleDateString("en-US",{month:"short",day:"numeric",year:"numeric"}),
        time,
        pick2: digits(vals[0]), pick3: digits(vals[1]),
        pick4: digits(vals[2]), pick5: digits(vals[3]),
        isYesterday: true,
      })
    }
  })
  renderBoxes()
  hideYesterdayPopup()
}

// ── RESET ─────────────────────────────────────────────────────
function showResetDialog() { document.getElementById("resetOverlay").style.display="flex"; closeDropdown() }
function hideResetDialog()  { document.getElementById("resetOverlay").style.display="none" }
function confirmReset()     { numberBoxes=[]; stateResults=[]; renderBoxes(); hideResetDialog() }

// ── UTILITY ───────────────────────────────────────────────────
function digits(s) { return (s||"").split("").map(n=>parseInt(n,10)).filter(n=>!isNaN(n)) }
function nyNow()   { return new Date(new Date().toLocaleString("en-US",{timeZone:"America/New_York"})) }

function timeToRank(t) {
  if (!t) return 999
  const m = t.match(/^(\d{1,2}):(\d{2})\s*(AM|PM)$/i)
  if (!m) return 999
  let h = parseInt(m[1],10)
  const min = parseInt(m[2],10), ap = m[3].toUpperCase()
  if (ap==="PM"&&h!==12) h+=12
  if (ap==="AM"&&h===12) h=0
  return (h-10)*2+(min>=30?1:0)
}
function sortDraws(a,b) {
  const ak=a.dayKey||a.date||"", bk=b.dayKey||b.date||""
  if (ak!==bk) return ak.localeCompare(bk)
  return (a.slotRank??timeToRank(a.time))-(b.slotRank??timeToRank(b.time))
}

// ================================================================
//  BOT FETCH LOGIC  —  DO NOT MODIFY
// ================================================================
function fixLen(s,n){ s=String(s||"").replace(/\D/g,""); return s.padEnd(n,"0").slice(0,n) }
function showLatest(d) {
  const $=id=>document.getElementById(id)
  $("status").textContent=$("captured_at").textContent=""
  if(d){
    $("status").textContent=d.status||"—"
    $("captured_at").textContent=d.captured_at||"—"
    $("pick2").textContent=fixLen(d.pick2,2)
    $("pick3").textContent=fixLen(d.pick3,3)
    $("pick4").textContent=fixLen(d.pick4,4)
    $("pick5").textContent=fixLen(d.pick5,5)
  }
}

async function loadLatest() {
  try {
    const r = await fetch("./latest.json?t="+Date.now(),{cache:"no-store"})
    if (!r.ok) return
    const arr = await r.json()
    if (!Array.isArray(arr)) return
    processedDrawIds.clear(); numberBoxes=[]
    arr.filter(resultIsDisplayable).sort((a,b)=>a.draw_id<b.draw_id?1:-1)
       .forEach(upsertBotResult)
  } catch(_) {}
}
loadLatest(); setInterval(loadLatest,15000)

function nyDate(iso){ if(!iso)return null; return new Date(new Date(iso).toLocaleString("en-US",{timeZone:"America/New_York"})) }
function slotFromIso(iso){ const d=nyDate(iso); if(!d)return null; const m=d.getMinutes(); d.setMinutes(m<30?0:30,0,0); return d }

function upsertBotResult(data) {
  if (!data?.draw_id || processedDrawIds.has(data.draw_id)) return
  const slot = slotFromIso(data.draw_id)
  if (!slot) return
  const dateLabel = slot.toLocaleDateString("en-US",{month:"short",day:"numeric",year:"numeric"})
  const timeLabel = slot.toLocaleTimeString("en-US",{hour:"numeric",minute:"2-digit"})
  numberBoxes.unshift({
    id:`bot-${data.draw_id}`, date:dateLabel, time:timeLabel,
    pick2:toD(data.pick2), pick3:toD(data.pick3),
    pick4:toD(data.pick4), pick5:toD(data.pick5),
    isYesterday:false,
  })
  processedDrawIds.add(data.draw_id)
  if(processedDrawIds.size>50){ const old=Array.from(processedDrawIds).slice(0,processedDrawIds.size-50); old.forEach(id=>processedDrawIds.delete(id)) }
  renderBoxes()
}
function toD(s){ return String(s||"").split("").map(n=>parseInt(n,10)) }

function isTodayNY(iso) {
  if(!iso)return false
  const d=new Date(iso), ny=new Date(d.toLocaleString("en-US",{timeZone:"America/New_York"})), now=nyNow()
  return ny.getFullYear()===now.getFullYear()&&ny.getMonth()===now.getMonth()&&ny.getDate()===now.getDate()
}
function nonZero(s){ return typeof s==="string"&&/[1-9]/.test(s) }
function resultIsDisplayable(d){ return d?.draw_id&&isTodayNY(d.draw_id)&&(nonZero(d.pick2)||nonZero(d.pick3)||nonZero(d.pick4)||nonZero(d.pick5)) }

// States.json loader — kept for server compatibility, results hidden from UI
let processedStateIds=new Set()
function upsertStateFromBot(item){
  if(!item?.id||processedStateIds.has(item.id))return
  const p3=Array.isArray(item.pick3)?item.pick3:digS(item.pick3,3)
  const p4=Array.isArray(item.pick4)?item.pick4:digS(item.pick4,4)
  stateResults.push({id:item.id,state:item.state,pick3:p3,pick4:p4,type:item.type==="yesterday"?"yesterday":"today",timestamp:item.timestamp||new Date().toISOString()})
  processedStateIds.add(item.id)
}
function digS(s,n){ return String(s||"").replace(/\D/g,"").slice(0,n).split("").map(d=>parseInt(d,10)) }

async function loadStatesFromBot(){
  try{
    const r=await fetch("./states.json?t="+Date.now(),{cache:"no-store"})
    if(!r.ok)return
    const arr=await r.json()
    if(!Array.isArray(arr))return
    let added=0
    for(const item of arr){ const b=processedStateIds.size; upsertStateFromBot(item); if(processedStateIds.size>b)added++ }
    // NOTE: renderStateResults() intentionally not called — state banner is hidden
    if(processedStateIds.size>500) processedStateIds=new Set(Array.from(processedStateIds).slice(-300))
  }catch{}
}
loadStatesFromBot(); setInterval(loadStatesFromBot,15000)

// Remote receiver
;(()=>{
  const ch=new BroadcastChannel("instantcash-remote")
  function onlyD(v,l){ return (v||"").toString().replace(/\D+/g,"").slice(0,l)||null }
  function applyRemote(p){
    const p3=onlyD(p?.picks?.pick3,3), p4=onlyD(p?.picks?.pick4,4)
    const seg=(p?.segment||"").trim(), day=(p?.day||"today")
    const e3=document.getElementById("pick3"), e4=document.getElementById("pick4")
    const es=document.getElementById("status"), ec=document.getElementById("captured_at")
    if(!e3||!e4||!es||!ec)return
    if(p3)e3.textContent=p3; if(p4)e4.textContent=p4
    es.textContent=`From remote • ${seg} • ${day}`
    ec.textContent=new Date().toLocaleString()
  }
  ch.onmessage=evt=>{ if(evt?.data?.type==="REMOTE_STATE_ENTRY")applyRemote(evt.data.payload) }
  console.log("[instantcash] receiver ready @",location.href)
})()