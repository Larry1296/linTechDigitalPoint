// A phone or tablet, also one asking for the "desktop site" (an iPad always does): what needs a computer is not offered
// there. The window's width does not tell: a computer's window can be narrow, or its screen enlarged.
export function isPhone() {
  const { userAgent = "", maxTouchPoints = 0 } = navigator;
  if (/Android|iPhone|iPad|iPod|Mobile/i.test(userAgent)) return true;
  return maxTouchPoints > 1 && (/Macintosh/.test(userAgent) || (/Linux/.test(userAgent) && window.screen.width < 1024));
}
