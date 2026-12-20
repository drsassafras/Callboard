(function(){let INFO=/** @type {Record<string,{spots:number,vines:boolean,film:boolean,grapes:boolean}>} */({"classic":{"spots":0,"vines":false,"film":false,"grapes":false},"dionysus":{"spots":5,"vines":true,"film":true,"grapes":true}}),SEL={"theme":"classic","mode":"auto"};
const d=document.documentElement,mq=window.matchMedia?window.matchMedia("(prefers-color-scheme: dark)"):null;
const ME=document.currentScript,NONCE=ME&&ME.nonce||"",ASSETS={"decor.js":["spots","vines","film","grapes"]},GOT=/** @type {Record<string,boolean>} */({});
/** @type {Record<string,string>} */const INTEGRITY={"decor.js":"__SRI_decor.js__"};
let TT=/** @type {{createScriptURL(s: string): string}|null} */(null);function SRC(/** @type {string} */ u){if(!TT&&window.trustedTypes&&window.trustedTypes.createPolicy)TT=window.trustedTypes.createPolicy("dionysus-theme",{createScriptURL:function(x){if(!/^\/static\/\w[\w.-]*\.js(\?v=[\w.+-]*)?$/.test(x))throw new TypeError("not one of the app's files");return x;}});return TT?TT.createScriptURL(u):u;}
/** @param {Record<string,unknown>} x */function need(x){const A=/** @type {Record<string,string[]>} */(ASSETS);Object.keys(A).forEach(function(f){if(GOT[f]||!(A[f]||[]).some(function(k){return x[k];}))return;GOT[f]=true;
const s=document.createElement("script");s.src=SRC("/static/"+f+"?v=__BUILD__");if(NONCE)s.nonce=NONCE;if(INTEGRITY[f]){s.integrity=INTEGRITY[f];s.crossOrigin="anonymous";}(document.head||d).appendChild(s);});}
/** @param {string} t @returns {unknown} */function fromJson(t){return JSON.parse(t);}
/** @returns {Record<string,string>|null} */function own(){try{const o=fromJson(localStorage.getItem("pc-theme")||"null");return o&&typeof o==="object"?/** @type {Record<string,string>} */(o):null;}catch{return null;}}
function apply(){const o=own()||{};let id=o.theme&&INFO[o.theme]?o.theme:SEL.theme,m=o.mode||SEL.mode;if(!INFO[id])id="dionysus";
if(m==="auto")m=mq&&mq.matches?"dark":"light";if(m!=="dark")m="light";const x=INFO[id]||{spots:0,vines:false,film:false,grapes:false};
d.setAttribute("data-theme",id);d.setAttribute("data-mode",m);d.setAttribute("data-vines",x.vines?"on":"off");d.setAttribute("data-film",x.film?"on":"off");d.setAttribute("data-spots",x.spots?"on":"off");d.setAttribute("data-grapes",x.grapes?"on":"off");
need(x);if(window.PCDECOR)window.PCDECOR.themed();}
apply();if(mq){if(mq.addEventListener)mq.addEventListener("change",apply);else if(mq.addListener)mq.addListener(apply);}
window.PCTHEME={apply:apply,use:/** @param {{theme:string,mode:string}} sel @param {typeof INFO} [info] */function(sel,info){if(info)INFO=info;SEL=sel;apply();},own:own,
setOwn:/** @param {Record<string,string>|null} o */function(o){try{if(o)localStorage.setItem("pc-theme",JSON.stringify(o));else localStorage.removeItem("pc-theme");}catch{/* storage unavailable */}apply();}};})();
