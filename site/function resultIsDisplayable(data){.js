function resultIsDisplayable(data){
  if (!data || data.status !== 'final') return false;                 // only final
  if (!isTodayNY(data.draw_id)) return false;                         // only today
  return /^\d{5}$/.test(String(data.pick5 || ''));                    // require full P5
}