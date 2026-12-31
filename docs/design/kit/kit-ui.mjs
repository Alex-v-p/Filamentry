// Floating surfaces and board layout helpers. Shared by every screen file; do not redefine these elsewhere.
import {i,btn,ib} from './kit.mjs';
// items: [icon, text, {hint, bad, off, on, href, right}] or '-' for a separator or {sub:'Group name'}
export const menu=(items,o={})=>`<ul class="menu" role="menu"${o.w?` style="width:${o.w}px"`:''} aria-label="${o.label||'Menu'}">${items.map(m=>m==='-'?'<li class="sep" role="separator"></li>':m.sub?`<li class="sub">${m.sub}</li>`:(([ic,t,x={}])=>`<li role="none"><button type="button" role="${x.on!==undefined?'menuitemradio':'menuitem'}"${x.on!==undefined?` aria-checked="${!!x.on}"`:''} class="${x.bad?'bad':''}${x.hover?' on':''}"${x.off?' disabled':''}>${ic?i(ic):''}<span class="grow">${t}${x.hint?`<br><span class="hint">${x.hint}</span>`:''}</span>${x.on?i('check'):x.right||''}</button></li>`)(m)).join('')}</ul>`;
export const pop=(title,body,foot,w)=>`<div class="pop col g16" role="dialog" aria-label="${title}"${w?` style="width:${w}px"`:''}><p class="t3">${title}</p>${body}${foot?`<div class="row g8 sp">${foot}</div>`:''}</div>`;
export const dialog=(title,body,foot,w)=>`<div class="dialog" role="dialog" aria-modal="true" aria-label="${title}"${w?` style="width:${w}px"`:''}><h2 class="t2">${title}</h2>${body}<div class="ft">${foot}</div></div>`;
// Whole-page overlay: put in opts.over of desk()/phone(); give the board a fixed height
export const modal=(d)=>`<div class="veil" style="display:grid;place-items:center">${d}</div>`;
export const sheet=(title,body,foot)=>`<div class="sheet" role="dialog" aria-modal="true" aria-label="${title}"><div class="bd"><div class="row sp"><h2 class="t2">${title}</h2>${ib('x','Close','quiet')}</div>${body}</div>${foot?`<div class="ft">${foot}</div>`:''}</div>`;
export const sheetOver=s=>`<div class="veil"></div><div style="position:absolute;left:0;right:0;bottom:0">${s}</div>`;
// ic 'warn' means something failed: it stays until closed, so it always has a close button
export const toast=(t,act,ic)=>`<div class="toast" role="${ic==='warn'?'alert':'status'}">${ic?i(ic):''}<span>${t}</span>${act?`<button type="button">${act}</button>`:''}${ic==='warn'?`<button type="button" aria-label="Close" style="display:flex">${i('x')}</button>`:''}</div>`;
// Mark on everything the sample AI made: answers, suggestions, runs
export const sampleMark=(t='Sample')=>`<span class="st warn pill">${i('info')}${t}</span>`;
export const toastOver=(t,act,ic,b=32)=>`<div style="position:absolute;left:0;right:0;bottom:${b}px;display:flex;justify-content:center;padding:0 16px">${toast(t,act,ic)}</div>`;
export const banner=(k,ic,t,act)=>`<div class="banner ${k}" role="${k==='bad'?'alert':'status'}">${i(ic)}<span class="grow">${t}</span>${act||''}</div>`;
export const tip=t=>`<span class="tip" role="tooltip">${t}</span>`;
export const check=(t,on,hint)=>`<label class="check"><input type="checkbox"${on?' checked':''}><span>${t}${hint?`<br><span class="s m" style="font-weight:400">${hint}</span>`:''}</span></label>`;
export const radio=(g,t,on,hint)=>`<label class="radio"><input type="radio" name="${g}"${on?' checked':''}><span>${t}${hint?`<br><span class="s m" style="font-weight:400">${hint}</span>`:''}</span></label>`;
export const busy=t=>`<button type="button" class="btn pri is-busy" aria-busy="true"><span class="spin"></span>${t}</button>`;
export const skTile=(ar='4/3')=>`<div><span class="skel" style="display:block;aspect-ratio:${ar};border-radius:var(--r-m)"></span><span class="skel" style="display:block;height:15px;width:64%;margin-top:14px"></span><span class="skel" style="display:block;height:14px;width:42%;margin-top:9px"></span></div>`;
export const skRow=(n=5)=>`<div class="panel" style="padding:4px 20px" aria-busy="true">${Array.from({length:n},(_,k)=>`<div class="row g16" style="padding:16px 0;${k?'border-top:1px solid var(--line)':''}"><span class="skel" style="width:44px;height:44px;border-radius:22px"></span><span class="col g8 grow"><span class="skel" style="height:14px;width:${46-k*4}%"></span><span class="skel" style="height:13px;width:${28-k*2}%"></span></span><span class="skel" style="height:14px;width:70px"></span></div>`).join('')}</div>`;
// empty / error block: same shape everywhere
export const block=(ic,title,text,act)=>`<div class="col g12" style="align-items:flex-start;max-width:440px">${i(ic,'width:28px;height:28px')}<h2 class="t2">${title}</h2><p class="m">${text}</p>${act?`<div class="row g8 wrap">${act}</div>`:''}</div>`;
// Explaining boards: numbered cells. cells: [label, when, html, {span}]
export const states=(title,intro,cells,o={})=>`<div style="padding:48px 56px 64px"><h1 class="t1">${title}</h1><p class="m" style="max-width:760px;margin-top:6px">${intro}</p><div style="display:grid;grid-template-columns:repeat(${o.cols||3},minmax(0,1fr));gap:40px 32px;margin-top:36px;align-items:start">${cells.map(([l,w,h,x={}],k)=>`<section class="col g12" style="min-width:0;${x.span?`grid-column:span ${x.span}`:''}"><div><h2 class="t3">${k+1}. ${l}</h2><p class="s m">${w}</p></div><div style="min-width:0">${h}</div></section>`).join('')}</div></div>`;

// The one header menu (desktop) and its order; the phone More tab lists the same
export const mainMenu=menu([['history','Activity'],['folder','Archived models',{right:'<span class="hint">3</span>'}],['ai','AI'],['cog','Settings'],['parts','Storage and backup'],['info','Keyboard shortcuts',{right:'<kbd>?</kbd>'}],'-',['right','Sign out']],{label:'More',w:260});
