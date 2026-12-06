// Runs only in the paired official player. Return public UI state, never credentials.
function nativeAccount(command, options = {}) {
  const platforms = {
    'www.huya.com': {
      identity: 'a[class*="UserHd--"][title], #J_duyaHeaderRight .nick, #J_duyaHeaderRight [class*="Nick"], [class*="UserHd"] [class*="Nick"], #hy-header-menu .nick',
      guest: '[class*="LoginHd--"]',
      menu: '.player-videotype-list li', trigger: '.player-videotype', current: '.player-videotype-cur'
    },
    'www.douyu.com': {
      identity: '.Header-login-wrap .Header-userName, .Header-login-wrap [class*="nick"], .Header-login-wrap a[href*="yuba.douyu.com/user/"]',
      guest: '.Header-login-wrap .UnLogin',
      menu: '[class*="tipList"] li, [class*="quality"] [role="option"], [class*="rateList"] li',
      trigger: '[class*="rateSwitch"], [class*="qualitySwitch"]'
    },
    'live.douyin.com': {
      identity: '#douyin-header-menuCt a[href*="/user/"], [data-e2e="user-info"] a[href*="/user/"], header [data-e2e="user-avatar"] a[href*="/user/"]',
      guest: '#douyin-header-menuCt button', menu: 'xg-definition li, xg-definition [data-index], [data-e2e="quality-selector"] [role="option"]',
      trigger: 'xg-definition, [data-e2e="quality-selector"]'
    },
    'www.youtube.com': {
      identity: 'ytd-multi-page-menu-renderer #channel-handle, ytd-active-account-header-renderer #account-name',
      guest: 'ytd-masthead a[href*="ServiceLogin"]',
      menu: '.ytp-quality-menu .ytp-menuitem, .ytp-settings-menu .ytp-menuitem[role="menuitemradio"]'
    }
  };
  const p = platforms[location.hostname];
  if (!p) return {error:'不支持此播放器'};
  const text = el => (el?.textContent || '').trim().replace(/\s+/g,' ');
  const visible = el => el && el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden';
  const guest = [...document.querySelectorAll(p.guest)].some(el => visible(el) &&
    (location.hostname !== 'live.douyin.com' || text(el) === '登录'));
  function profileLabel(el) {
    const label=el.getAttribute('title') || text(el);
    if (label) return label.slice(0,120);
    const href=el.getAttribute('href');
    if (!href) return '';
    try { return new URL(href,location.origin).pathname.slice(0,120); } catch { return ''; }
  }
  const account = guest ? '' : ([...document.querySelectorAll(p.identity)].map(profileLabel).find(Boolean) || '');
  const result = {account, status:guest ? 'guest' : account ? 'identified' : 'unknown'};
  if (command === 'identity') return result;
  if (!account || options.account !== account) return {...result,error:'当前账号已变化或尚未识别，请重新确认'};
  const qualityText = /^(?:自动|原画|蓝光|超清|高清|流畅|标清|极速|臻享|极清|杜比|[248]K|Auto\b|\d{3,4}[pP])[^\n]{0,25}$/i;
  const items = [...document.querySelectorAll(p.menu)].map(el => ({el,label:text(el)}))
    .filter(({el,label}) => qualityText.test(label) && !el.matches('[disabled],[aria-disabled="true"]'));
  result.qualities = [...new Set(items.map(row=>row.label))];
  const active = items.find(({el})=>el.matches('[aria-checked="true"],[aria-selected="true"],.on,.active,.selected'));
  result.current = active?.label || (p.current ? text(document.querySelector(p.current)) : '');
  if (command === 'chooseQuality') {
    const choice = items.find(row=>row.label === options.label);
    if (!choice) return {...result,error:'该档位已不可选，请刷新'};
    choice.el.click();
    return {...result,submitted:true};
  }
  if (!items.length && options.openMenu) {
    if (location.hostname === 'www.youtube.com') {
      const entry = [...document.querySelectorAll('.ytp-settings-menu .ytp-menuitem')].find(el=>
        visible(el) && /^(Quality|画质|清晰度|畫質)$/i.test(text(el.querySelector('.ytp-menuitem-label'))));
      if (entry) entry.click();
      else if (!visible(document.querySelector('.ytp-settings-menu'))) document.querySelector('.ytp-settings-button')?.click();
    } else {
      const trigger=document.querySelector(p.trigger);
      trigger?.dispatchEvent(new MouseEvent('mouseover',{bubbles:true}));
    }
  }
  return result;
}
