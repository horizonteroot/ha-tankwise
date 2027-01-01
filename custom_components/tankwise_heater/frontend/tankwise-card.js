var t,e,i,o,n,s;const a=globalThis,r=a.ShadowRoot&&(void 0===a.ShadyCSS||a.ShadyCSS.nativeShadow)&&"adoptedStyleSheets"in Document.prototype&&"replace"in CSSStyleSheet.prototype,l=Symbol(),c=new WeakMap;let d=class{constructor(t,e,i){if(this._$cssResult$=!0,i!==l)throw Error("CSSResult is not constructable. Use `unsafeCSS` or `css` instead.");this.cssText=t,this.t=e}get styleSheet(){let t=this.o;const e=this.t;if(r&&void 0===t){const i=void 0!==e&&1===e.length;i&&(t=c.get(e)),void 0===t&&((this.o=t=new CSSStyleSheet).replaceSync(this.cssText),i&&c.set(e,t))}return t}toString(){return this.cssText}};const h=(t,...e)=>{const i=1===t.length?t[0]:e.reduce((e,i,o)=>e+(t=>{if(!0===t._$cssResult$)return t.cssText;if("number"==typeof t)return t;throw Error("Value passed to 'css' function must be a 'css' function result: "+t+". Use 'unsafeCSS' to pass non-literal values, but take care to ensure page security.")})(i)+t[o+1],t[0]);return new d(i,t,l)},u=r?t=>t:t=>t instanceof CSSStyleSheet?(t=>{let e="";for(const i of t.cssRules)e+=i.cssText;return(t=>new d("string"==typeof t?t:t+"",void 0,l))(e)})(t):t,{is:p,defineProperty:_,getOwnPropertyDescriptor:g,getOwnPropertyNames:f,getOwnPropertySymbols:m,getPrototypeOf:w}=Object,b=globalThis,v=b.trustedTypes,$=v?v.emptyScript:"",y=b.reactiveElementPolyfillSupport,x=(t,e)=>t,k={toAttribute(t,e){switch(e){case Boolean:t=t?$:null;break;case Object:case Array:t=null==t?t:JSON.stringify(t)}return t},fromAttribute(t,e){let i=t;switch(e){case Boolean:i=null!==t;break;case Number:i=null===t?null:Number(t);break;case Object:case Array:try{i=JSON.parse(t)}catch(t){i=null}}return i}},A=(t,e)=>!p(t,e),C={attribute:!0,type:String,converter:k,reflect:!1,useDefault:!1,hasChanged:A};null!==(t=Symbol.metadata)&&void 0!==t||(Symbol.metadata=Symbol("metadata")),null!==(e=b.litPropertyMetadata)&&void 0!==e||(b.litPropertyMetadata=new WeakMap);let E=class extends HTMLElement{static addInitializer(t){var e;this._$Ei(),(null!==(e=this.l)&&void 0!==e?e:this.l=[]).push(t)}static get observedAttributes(){return this.finalize(),this._$Eh&&[...this._$Eh.keys()]}static createProperty(t,e=C){if(e.state&&(e.attribute=!1),this._$Ei(),this.prototype.hasOwnProperty(t)&&((e=Object.create(e)).wrapped=!0),this.elementProperties.set(t,e),!e.noAccessor){const i=Symbol(),o=this.getPropertyDescriptor(t,i,e);void 0!==o&&_(this.prototype,t,o)}}static getPropertyDescriptor(t,e,i){var o;const{get:n,set:s}=null!==(o=g(this.prototype,t))&&void 0!==o?o:{get(){return this[e]},set(t){this[e]=t}};return{get:n,set(e){const o=null==n?void 0:n.call(this);null==s||s.call(this,e),this.requestUpdate(t,o,i)},configurable:!0,enumerable:!0}}static getPropertyOptions(t){var e;return null!==(e=this.elementProperties.get(t))&&void 0!==e?e:C}static _$Ei(){if(this.hasOwnProperty(x("elementProperties")))return;const t=w(this);t.finalize(),void 0!==t.l&&(this.l=[...t.l]),this.elementProperties=new Map(t.elementProperties)}static finalize(){if(this.hasOwnProperty(x("finalized")))return;if(this.finalized=!0,this._$Ei(),this.hasOwnProperty(x("properties"))){const t=this.properties,e=[...f(t),...m(t)];for(const i of e)this.createProperty(i,t[i])}const t=this[Symbol.metadata];if(null!==t){const e=litPropertyMetadata.get(t);if(void 0!==e)for(const[t,i]of e)this.elementProperties.set(t,i)}this._$Eh=new Map;for(const[t,e]of this.elementProperties){const i=this._$Eu(t,e);void 0!==i&&this._$Eh.set(i,t)}this.elementStyles=this.finalizeStyles(this.styles)}static finalizeStyles(t){const e=[];if(Array.isArray(t)){const i=new Set(t.flat(1/0).reverse());for(const t of i)e.unshift(u(t))}else void 0!==t&&e.push(u(t));return e}static _$Eu(t,e){const i=e.attribute;return!1===i?void 0:"string"==typeof i?i:"string"==typeof t?t.toLowerCase():void 0}constructor(){super(),this._$Ep=void 0,this.isUpdatePending=!1,this.hasUpdated=!1,this._$Em=null,this._$Ev()}_$Ev(){var t;this._$ES=new Promise(t=>this.enableUpdating=t),this._$AL=new Map,this._$E_(),this.requestUpdate(),null===(t=this.constructor.l)||void 0===t||t.forEach(t=>t(this))}addController(t){var e,i;(null!==(e=this._$EO)&&void 0!==e?e:this._$EO=new Set).add(t),void 0!==this.renderRoot&&this.isConnected&&(null===(i=t.hostConnected)||void 0===i||i.call(t))}removeController(t){var e;null===(e=this._$EO)||void 0===e||e.delete(t)}_$E_(){const t=new Map,e=this.constructor.elementProperties;for(const i of e.keys())this.hasOwnProperty(i)&&(t.set(i,this[i]),delete this[i]);t.size>0&&(this._$Ep=t)}createRenderRoot(){var t;const e=null!==(t=this.shadowRoot)&&void 0!==t?t:this.attachShadow(this.constructor.shadowRootOptions);return((t,e)=>{if(r)t.adoptedStyleSheets=e.map(t=>t instanceof CSSStyleSheet?t:t.styleSheet);else for(const i of e){const e=document.createElement("style"),o=a.litNonce;void 0!==o&&e.setAttribute("nonce",o),e.textContent=i.cssText,t.appendChild(e)}})(e,this.constructor.elementStyles),e}connectedCallback(){var t,e;null!==(t=this.renderRoot)&&void 0!==t||(this.renderRoot=this.createRenderRoot()),this.enableUpdating(!0),null===(e=this._$EO)||void 0===e||e.forEach(t=>{var e;return null===(e=t.hostConnected)||void 0===e?void 0:e.call(t)})}enableUpdating(t){}disconnectedCallback(){var t;null===(t=this._$EO)||void 0===t||t.forEach(t=>{var e;return null===(e=t.hostDisconnected)||void 0===e?void 0:e.call(t)})}attributeChangedCallback(t,e,i){this._$AK(t,i)}_$ET(t,e){var i;const o=this.constructor.elementProperties.get(t),n=this.constructor._$Eu(t,o);if(void 0!==n&&!0===o.reflect){const s=(void 0!==(null===(i=o.converter)||void 0===i?void 0:i.toAttribute)?o.converter:k).toAttribute(e,o.type);this._$Em=t,null==s?this.removeAttribute(n):this.setAttribute(n,s),this._$Em=null}}_$AK(t,e){var i,o,n;const s=this.constructor,a=s._$Eh.get(t);if(void 0!==a&&this._$Em!==a){const t=s.getPropertyOptions(a),r="function"==typeof t.converter?{fromAttribute:t.converter}:void 0!==(null===(i=t.converter)||void 0===i?void 0:i.fromAttribute)?t.converter:k;this._$Em=a;const l=r.fromAttribute(e,t.type);this[a]=null!==(n=null!=l?l:null===(o=this._$Ej)||void 0===o?void 0:o.get(a))&&void 0!==n?n:l,this._$Em=null}}requestUpdate(t,e,i,o=!1,n){var s,a;if(void 0!==t){const r=this.constructor;if(!1===o&&(n=this[t]),null!=i||(i=r.getPropertyOptions(t)),!((null!==(s=i.hasChanged)&&void 0!==s?s:A)(n,e)||i.useDefault&&i.reflect&&n===(null===(a=this._$Ej)||void 0===a?void 0:a.get(t))&&!this.hasAttribute(r._$Eu(t,i))))return;this.C(t,e,i)}!1===this.isUpdatePending&&(this._$ES=this._$EP())}C(t,e,{useDefault:i,reflect:o,wrapped:n},s){var a,r,l;i&&!(null!==(a=this._$Ej)&&void 0!==a?a:this._$Ej=new Map).has(t)&&(this._$Ej.set(t,null!==(r=null!=s?s:e)&&void 0!==r?r:this[t]),!0!==n||void 0!==s)||(this._$AL.has(t)||(this.hasUpdated||i||(e=void 0),this._$AL.set(t,e)),!0===o&&this._$Em!==t&&(null!==(l=this._$Eq)&&void 0!==l?l:this._$Eq=new Set).add(t))}async _$EP(){this.isUpdatePending=!0;try{await this._$ES}catch(t){Promise.reject(t)}const t=this.scheduleUpdate();return null!=t&&await t,!this.isUpdatePending}scheduleUpdate(){return this.performUpdate()}performUpdate(){var t,e;if(!this.isUpdatePending)return;if(!this.hasUpdated){if(null!==(t=this.renderRoot)&&void 0!==t||(this.renderRoot=this.createRenderRoot()),this._$Ep){for(const[t,e]of this._$Ep)this[t]=e;this._$Ep=void 0}const e=this.constructor.elementProperties;if(e.size>0)for(const[t,i]of e){const{wrapped:e}=i,o=this[t];!0!==e||this._$AL.has(t)||void 0===o||this.C(t,void 0,i,o)}}let i=!1;const o=this._$AL;try{i=this.shouldUpdate(o),i?(this.willUpdate(o),null===(e=this._$EO)||void 0===e||e.forEach(t=>{var e;return null===(e=t.hostUpdate)||void 0===e?void 0:e.call(t)}),this.update(o)):this._$EM()}catch(o){throw i=!1,this._$EM(),o}i&&this._$AE(o)}willUpdate(t){}_$AE(t){var e;null===(e=this._$EO)||void 0===e||e.forEach(t=>{var e;return null===(e=t.hostUpdated)||void 0===e?void 0:e.call(t)}),this.hasUpdated||(this.hasUpdated=!0,this.firstUpdated(t)),this.updated(t)}_$EM(){this._$AL=new Map,this.isUpdatePending=!1}get updateComplete(){return this.getUpdateComplete()}getUpdateComplete(){return this._$ES}shouldUpdate(t){return!0}update(t){this._$Eq&&(this._$Eq=this._$Eq.forEach(t=>this._$ET(t,this[t]))),this._$EM()}updated(t){}firstUpdated(t){}};E.elementStyles=[],E.shadowRootOptions={mode:"open"},E[x("elementProperties")]=new Map,E[x("finalized")]=new Map,null==y||y({ReactiveElement:E}),(null!==(i=b.reactiveElementVersions)&&void 0!==i?i:b.reactiveElementVersions=[]).push("2.1.2");const M=globalThis,S=t=>t,T=M.trustedTypes,P=T?T.createPolicy("lit-html",{createHTML:t=>t}):void 0,z="$lit$",B=`lit$${Math.random().toFixed(9).slice(2)}$`,U="?"+B,O=`<${U}>`,D=document,H=()=>D.createComment(""),N=t=>null===t||"object"!=typeof t&&"function"!=typeof t,j=Array.isArray,L="[ \t\n\f\r]",R=/<(?:(!--|\/[^a-zA-Z])|(\/?[a-zA-Z][^>\s]*)|(\/?$))/g,W=/-->/g,I=/>/g,F=RegExp(`>|${L}(?:([^\\s"'>=/]+)(${L}*=${L}*(?:[^ \t\n\f\r"'\`<>=]|("|')|))|$)`,"g"),G=/'/g,q=/"/g,V=/^(?:script|style|textarea|title)$/i,Y=t=>(e,...i)=>({_$litType$:t,strings:e,values:i}),J=Y(1),K=Y(2),Z=Symbol.for("lit-noChange"),Q=Symbol.for("lit-nothing"),X=new WeakMap,tt=D.createTreeWalker(D,129);function et(t,e){if(!j(t)||!t.hasOwnProperty("raw"))throw Error("invalid template strings array");return void 0!==P?P.createHTML(e):e}const it=(t,e)=>{const i=t.length-1,o=[];let n,s=2===e?"<svg>":3===e?"<math>":"",a=R;for(let e=0;e<i;e++){const i=t[e];let r,l,c=-1,d=0;for(;d<i.length&&(a.lastIndex=d,l=a.exec(i),null!==l);)d=a.lastIndex,a===R?"!--"===l[1]?a=W:void 0!==l[1]?a=I:void 0!==l[2]?(V.test(l[2])&&(n=RegExp("</"+l[2],"g")),a=F):void 0!==l[3]&&(a=F):a===F?">"===l[0]?(a=null!=n?n:R,c=-1):void 0===l[1]?c=-2:(c=a.lastIndex-l[2].length,r=l[1],a=void 0===l[3]?F:'"'===l[3]?q:G):a===q||a===G?a=F:a===W||a===I?a=R:(a=F,n=void 0);const h=a===F&&t[e+1].startsWith("/>")?" ":"";s+=a===R?i+O:c>=0?(o.push(r),i.slice(0,c)+z+i.slice(c)+B+h):i+B+(-2===c?e:h)}return[et(t,s+(t[i]||"<?>")+(2===e?"</svg>":3===e?"</math>":"")),o]};class ot{constructor({strings:t,_$litType$:e},i){let o;this.parts=[];let n=0,s=0;const a=t.length-1,r=this.parts,[l,c]=it(t,e);if(this.el=ot.createElement(l,i),tt.currentNode=this.el.content,2===e||3===e){const t=this.el.content.firstChild;t.replaceWith(...t.childNodes)}for(;null!==(o=tt.nextNode())&&r.length<a;){if(1===o.nodeType){if(o.hasAttributes())for(const t of o.getAttributeNames())if(t.endsWith(z)){const e=c[s++],i=o.getAttribute(t).split(B),a=/([.?@])?(.*)/.exec(e);r.push({type:1,index:n,name:a[2],strings:i,ctor:"."===a[1]?lt:"?"===a[1]?ct:"@"===a[1]?dt:rt}),o.removeAttribute(t)}else t.startsWith(B)&&(r.push({type:6,index:n}),o.removeAttribute(t));if(V.test(o.tagName)){const t=o.textContent.split(B),e=t.length-1;if(e>0){o.textContent=T?T.emptyScript:"";for(let i=0;i<e;i++)o.append(t[i],H()),tt.nextNode(),r.push({type:2,index:++n});o.append(t[e],H())}}}else if(8===o.nodeType)if(o.data===U)r.push({type:2,index:n});else{let t=-1;for(;-1!==(t=o.data.indexOf(B,t+1));)r.push({type:7,index:n}),t+=B.length-1}n++}}static createElement(t,e){const i=D.createElement("template");return i.innerHTML=t,i}}function nt(t,e,i=t,o){var n,s,a;if(e===Z)return e;let r=void 0!==o?null===(n=i._$Co)||void 0===n?void 0:n[o]:i._$Cl;const l=N(e)?void 0:e._$litDirective$;return(null==r?void 0:r.constructor)!==l&&(null===(s=null==r?void 0:r._$AO)||void 0===s||s.call(r,!1),void 0===l?r=void 0:(r=new l(t),r._$AT(t,i,o)),void 0!==o?(null!==(a=i._$Co)&&void 0!==a?a:i._$Co=[])[o]=r:i._$Cl=r),void 0!==r&&(e=nt(t,r._$AS(t,e.values),r,o)),e}class st{constructor(t,e){this._$AV=[],this._$AN=void 0,this._$AD=t,this._$AM=e}get parentNode(){return this._$AM.parentNode}get _$AU(){return this._$AM._$AU}u(t){var e;const{el:{content:i},parts:o}=this._$AD,n=(null!==(e=null==t?void 0:t.creationScope)&&void 0!==e?e:D).importNode(i,!0);tt.currentNode=n;let s=tt.nextNode(),a=0,r=0,l=o[0];for(;void 0!==l;){if(a===l.index){let e;2===l.type?e=new at(s,s.nextSibling,this,t):1===l.type?e=new l.ctor(s,l.name,l.strings,this,t):6===l.type&&(e=new ht(s,this,t)),this._$AV.push(e),l=o[++r]}a!==(null==l?void 0:l.index)&&(s=tt.nextNode(),a++)}return tt.currentNode=D,n}p(t){let e=0;for(const i of this._$AV)void 0!==i&&(void 0!==i.strings?(i._$AI(t,i,e),e+=i.strings.length-2):i._$AI(t[e])),e++}}class at{get _$AU(){var t,e;return null!==(e=null===(t=this._$AM)||void 0===t?void 0:t._$AU)&&void 0!==e?e:this._$Cv}constructor(t,e,i,o){var n;this.type=2,this._$AH=Q,this._$AN=void 0,this._$AA=t,this._$AB=e,this._$AM=i,this.options=o,this._$Cv=null===(n=null==o?void 0:o.isConnected)||void 0===n||n}get parentNode(){let t=this._$AA.parentNode;const e=this._$AM;return void 0!==e&&11===(null==t?void 0:t.nodeType)&&(t=e.parentNode),t}get startNode(){return this._$AA}get endNode(){return this._$AB}_$AI(t,e=this){t=nt(this,t,e),N(t)?t===Q||null==t||""===t?(this._$AH!==Q&&this._$AR(),this._$AH=Q):t!==this._$AH&&t!==Z&&this._(t):void 0!==t._$litType$?this.$(t):void 0!==t.nodeType?this.T(t):(t=>j(t)||"function"==typeof(null==t?void 0:t[Symbol.iterator]))(t)?this.k(t):this._(t)}O(t){return this._$AA.parentNode.insertBefore(t,this._$AB)}T(t){this._$AH!==t&&(this._$AR(),this._$AH=this.O(t))}_(t){this._$AH!==Q&&N(this._$AH)?this._$AA.nextSibling.data=t:this.T(D.createTextNode(t)),this._$AH=t}$(t){var e;const{values:i,_$litType$:o}=t,n="number"==typeof o?this._$AC(t):(void 0===o.el&&(o.el=ot.createElement(et(o.h,o.h[0]),this.options)),o);if((null===(e=this._$AH)||void 0===e?void 0:e._$AD)===n)this._$AH.p(i);else{const t=new st(n,this),e=t.u(this.options);t.p(i),this.T(e),this._$AH=t}}_$AC(t){let e=X.get(t.strings);return void 0===e&&X.set(t.strings,e=new ot(t)),e}k(t){j(this._$AH)||(this._$AH=[],this._$AR());const e=this._$AH;let i,o=0;for(const n of t)o===e.length?e.push(i=new at(this.O(H()),this.O(H()),this,this.options)):i=e[o],i._$AI(n),o++;o<e.length&&(this._$AR(i&&i._$AB.nextSibling,o),e.length=o)}_$AR(t=this._$AA.nextSibling,e){var i;for(null===(i=this._$AP)||void 0===i||i.call(this,!1,!0,e);t!==this._$AB;){const e=S(t).nextSibling;S(t).remove(),t=e}}setConnected(t){var e;void 0===this._$AM&&(this._$Cv=t,null===(e=this._$AP)||void 0===e||e.call(this,t))}}class rt{get tagName(){return this.element.tagName}get _$AU(){return this._$AM._$AU}constructor(t,e,i,o,n){this.type=1,this._$AH=Q,this._$AN=void 0,this.element=t,this.name=e,this._$AM=o,this.options=n,i.length>2||""!==i[0]||""!==i[1]?(this._$AH=Array(i.length-1).fill(new String),this.strings=i):this._$AH=Q}_$AI(t,e=this,i,o){const n=this.strings;let s=!1;if(void 0===n)t=nt(this,t,e,0),s=!N(t)||t!==this._$AH&&t!==Z,s&&(this._$AH=t);else{const o=t;let a,r;for(t=n[0],a=0;a<n.length-1;a++)r=nt(this,o[i+a],e,a),r===Z&&(r=this._$AH[a]),s||(s=!N(r)||r!==this._$AH[a]),r===Q?t=Q:t!==Q&&(t+=(null!=r?r:"")+n[a+1]),this._$AH[a]=r}s&&!o&&this.j(t)}j(t){t===Q?this.element.removeAttribute(this.name):this.element.setAttribute(this.name,null!=t?t:"")}}class lt extends rt{constructor(){super(...arguments),this.type=3}j(t){this.element[this.name]=t===Q?void 0:t}}class ct extends rt{constructor(){super(...arguments),this.type=4}j(t){this.element.toggleAttribute(this.name,!!t&&t!==Q)}}class dt extends rt{constructor(t,e,i,o,n){super(t,e,i,o,n),this.type=5}_$AI(t,e=this){var i;if((t=null!==(i=nt(this,t,e,0))&&void 0!==i?i:Q)===Z)return;const o=this._$AH,n=t===Q&&o!==Q||t.capture!==o.capture||t.once!==o.once||t.passive!==o.passive,s=t!==Q&&(o===Q||n);n&&this.element.removeEventListener(this.name,this,o),s&&this.element.addEventListener(this.name,this,t),this._$AH=t}handleEvent(t){var e,i;"function"==typeof this._$AH?this._$AH.call(null!==(i=null===(e=this.options)||void 0===e?void 0:e.host)&&void 0!==i?i:this.element,t):this._$AH.handleEvent(t)}}class ht{constructor(t,e,i){this.element=t,this.type=6,this._$AN=void 0,this._$AM=e,this.options=i}get _$AU(){return this._$AM._$AU}_$AI(t){nt(this,t)}}const ut=M.litHtmlPolyfillSupport;null==ut||ut(ot,at),(null!==(o=M.litHtmlVersions)&&void 0!==o?o:M.litHtmlVersions=[]).push("3.3.3");const pt=globalThis;class _t extends E{constructor(){super(...arguments),this.renderOptions={host:this},this._$Do=void 0}createRenderRoot(){var t,e;const i=super.createRenderRoot();return null!==(t=(e=this.renderOptions).renderBefore)&&void 0!==t||(e.renderBefore=i.firstChild),i}update(t){const e=this.render();this.hasUpdated||(this.renderOptions.isConnected=this.isConnected),super.update(t),this._$Do=((t,e,i)=>{var o,n;const s=null!==(o=null==i?void 0:i.renderBefore)&&void 0!==o?o:e;let a=s._$litPart$;if(void 0===a){const t=null!==(n=null==i?void 0:i.renderBefore)&&void 0!==n?n:null;s._$litPart$=a=new at(e.insertBefore(H(),t),t,void 0,null!=i?i:{})}return a._$AI(t),a})(e,this.renderRoot,this.renderOptions)}connectedCallback(){var t;super.connectedCallback(),null===(t=this._$Do)||void 0===t||t.setConnected(!0)}disconnectedCallback(){var t;super.disconnectedCallback(),null===(t=this._$Do)||void 0===t||t.setConnected(!1)}render(){return Z}}_t._$litElement$=!0,_t.finalized=!0,null===(n=pt.litElementHydrateSupport)||void 0===n||n.call(pt,{LitElement:_t});const gt=pt.litElementPolyfillSupport;null==gt||gt({LitElement:_t}),(null!==(s=pt.litElementVersions)&&void 0!==s?s:pt.litElementVersions=[]).push("4.2.2");const ft=[[10,37,99,235],[24,6,182,212],[38,20,184,166],[46,245,158,11],[56,249,115,22],[66,239,68,68],[75,190,18,60]],mt=t=>Math.round(t).toString(16).padStart(2,"0");function wt(t){const e=ft[0],i=ft[ft.length-1];if(!(t>e[0]))return`#${mt(e[1])}${mt(e[2])}${mt(e[3])}`;if(t>=i[0])return`#${mt(i[1])}${mt(i[2])}${mt(i[3])}`;for(let e=1;e<ft.length;e++){const i=ft[e];if(t<=i[0]){const o=ft[e-1],n=(t-o[0])/(i[0]-o[0]);return`#${mt(o[1]+(i[1]-o[1])*n)}${mt(o[2]+(i[2]-o[2])*n)}${mt(o[3]+(i[3]-o[3])*n)}`}}return"#be123c"}const bt="#2563eb",vt=new Set(["unknown","unavailable","","none"]);function $t(t,e){if(!t||!e)return;const i=t.states[e];return i&&!vt.has(i.state)?i:void 0}function yt(t){if(null==t||""===t)return null;const e=Number(t);return Number.isFinite(e)?e:null}function xt(t,e){const i=$t(t,e);return i?"on"===i.state||"off"!==i.state&&null:null}function kt(t){if("string"!=typeof t||!t)return null;const e=Date.parse(t);return Number.isFinite(e)?e:null}function At(t,e,i){return Math.min(Math.max(t,e),i)}const Ct=135,Et=270;function Mt(t,e=60){const i=t*Math.PI/180;return[75+e*Math.cos(i),74+e*Math.sin(i)]}function St(t,e){const i=t.maximum-t.minimum||1;return Ct+Et*At((e-t.minimum)/i,0,1)}function Tt(t,e){const[i,o]=Mt(t),[n,s]=Mt(e),a=e-t>180?1:0;return`M${i.toFixed(2)} ${o.toFixed(2)}A60 60 0 ${a} 1 ${n.toFixed(2)} ${s.toFixed(2)}`}function Pt(t,e,i,o){const n=e-75,s=i-74,a=Math.sqrt(n*n+s*s);if(!o&&(a<43||a>76))return null;let r=(180*Math.atan2(s,n)/Math.PI-Ct+720)%360;r>Et&&(r=r>315?0:Et);const l=t.minimum+r/Et*(t.maximum-t.minimum);return At(Math.round(l),Math.ceil(t.minimum),Math.floor(t.maximum))}const zt={loading:"Loading TankWise…",error:"TankWise is not available",error_hint:"Check that the integration is set up and loaded.",render_error:"TankWise could not draw this card",title:"Water heater",shower_at:"of shower at {temperature} °C",liters_unit:"L",charge:"Charge",mean:"Mean",useful:"Useful",outlet:"Outlet",inlet:"Inlet",layer:"{temperature} °C · {liters} L",comfort_line:"Comfort {temperature} °C",no_profile:"No data",target:"Target",target_plan_short:"Plan",target_boost:"Boost",now_at:"now {temperature}°",owner_idle:"TankWise · idle",owner_at:"Plan target · at {time}",owner_slot:"Plan target · {start}–{end}",owner_heating:"TankWise · heating",owner_boost:"Manual boost",owner_you:"Your target",dial_label:"Target temperature",dial_value:"{temperature} °C",decrease:"Lower the target by 1 °C",increase:"Raise the target by 1 °C",countdown:"Boost in {seconds} s",cancel:"Cancel",boost:"Boost",cancel_boost:"Cancel boost",boost_skipped:"Already at {temperature} °C · boost not started",starting:"Starting boost…",appointment:"Next appointment",appointment_line:"{name} · {time} · {liters} L",appointment_short:"{name} · {time}",appointment_temps:"Predicted {predicted} °C · needed {required} °C",appointment_predicted:"Predicted {predicted} °C",no_appointment:"No appointment in the plan",covered:"Covered",at_risk:"At risk",heating:"Heating",next_heating:"Next heating",heating_now:"Heating now · {power} W",heating_now_plain:"Heating now",boost_until:"Boost until {temperature} °C",boost_plain:"Boost",boost_left:"~{minutes} min left",boost_waiting:"waiting for the confirmation…",until_time:"until {time}",nothing_planned:"Nothing planned",origin_solar:"Solar surplus",origin_grid:"Off-peak grid",origin_rescue:"Rescue",origin_boost:"Manual boost",tomorrow:"tomorrow",actuator:"Actuator",regulator:"Diverter",regulator_automatic:"Diverter · Automatic",regulator_manual:"Diverter · Manual",heater_switch:"Water heater switch",switch_on:"On",switch_off:"Off",unknown:"Unknown",today:"Today",shortages:"{count} water shortages · 7 days",shortage_one:"1 water shortage · 7 days",no_shortages:"No water shortages · 7 days",mode_auto:"Auto",mode_eco:"Eco",mode_comfort:"Comfort",mode_holiday:"Holiday",mode_shadow:"Shadow",mode_off:"Off",no_probe:"No probe",no_probe_backup:"No probe: heating with the backup",ed_entry:"TankWise entry",ed_only_entry:"(the only one)",ed_title:"Title",ed_theme:"Style",ed_theme_glass:"Dark",ed_theme_auto:"Follow the Home Assistant theme",ed_size:"Size",ed_size_full:"Full",ed_size_compact:"Compact",ed_language:"Language",ed_language_auto:"Automatic (your profile, then the server)",ed_language_es:"Spanish",ed_language_en:"English",ed_sections:"What the card shows",ed_show_dial:"Target temperature dial",ed_show_appointment:"Next appointment",ed_show_heating:"Heating",ed_show_boost_button:"Boost button",ed_show_actuator:"Actuator",ed_show_footer:"Cost and shortages",ed_behaviour:"Behaviour",ed_dial_readonly:"Read-only dial (no boost)",ed_animations:"Animations",ed_entities:"Entities (optional)",ed_entities_hint:"The card finds every entity from the TankWise entry. Fill one in only to replace it."},Bt={loading:"Cargando TankWise…",error:"TankWise no está disponible",error_hint:"Comprueba que la integración está configurada y cargada.",render_error:"TankWise no ha podido dibujar esta tarjeta",title:"Termo",shower_at:"de ducha a {temperature} °C",liters_unit:"L",charge:"Carga",mean:"Media",useful:"Útil",outlet:"Salida",inlet:"Entrada",layer:"{temperature} °C · {liters} L",comfort_line:"Confort {temperature} °C",no_profile:"Sin datos",target:"Objetivo",target_plan_short:"Plan",target_boost:"Boost",now_at:"ahora {temperature}°",owner_idle:"TankWise · en reposo",owner_at:"Objetivo del plan · a las {time}",owner_slot:"Objetivo del plan · {start}–{end}",owner_heating:"TankWise · calentando",owner_boost:"Boost manual",owner_you:"Tu objetivo",dial_label:"Temperatura objetivo",dial_value:"{temperature} °C",decrease:"Bajar el objetivo 1 °C",increase:"Subir el objetivo 1 °C",countdown:"Boost en {seconds} s",cancel:"Cancelar",boost:"Boost",cancel_boost:"Cancelar boost",boost_skipped:"Ya está a {temperature} °C · boost no iniciado",starting:"Lanzando el boost…",appointment:"Próxima cita",appointment_line:"{name} · {time} · {liters} L",appointment_short:"{name} · {time}",appointment_temps:"Prevista {predicted} °C · necesaria {required} °C",appointment_predicted:"Prevista {predicted} °C",no_appointment:"Sin citas en el plan",covered:"Cubierta",at_risk:"En riesgo",heating:"Calentamiento",next_heating:"Próximo calentamiento",heating_now:"Calentando ahora · {power} W",heating_now_plain:"Calentando ahora",boost_until:"Boost hasta {temperature} °C",boost_plain:"Boost",boost_left:"quedan ~{minutes} min",boost_waiting:"esperando la confirmación…",until_time:"hasta las {time}",nothing_planned:"Nada programado",origin_solar:"Excedente solar",origin_grid:"Red en valle",origin_rescue:"Rescate",origin_boost:"Boost manual",tomorrow:"mañana",actuator:"Actuador",regulator:"Derivador",regulator_automatic:"Derivador · Automático",regulator_manual:"Derivador · Manual",heater_switch:"Enchufe del termo",switch_on:"Encendido",switch_off:"Apagado",unknown:"Desconocido",today:"Hoy",shortages:"{count} faltas de agua · 7 días",shortage_one:"1 falta de agua · 7 días",no_shortages:"Sin faltas de agua · 7 días",mode_auto:"Auto",mode_eco:"Eco",mode_comfort:"Confort",mode_holiday:"Vacaciones",mode_shadow:"Sombra",mode_off:"Apagado",no_probe:"Sin sonda",no_probe_backup:"Sin sonda: calentando con respaldo",ed_entry:"Entrada de TankWise",ed_only_entry:"(la única)",ed_title:"Título",ed_theme:"Estilo",ed_theme_glass:"Oscuro",ed_theme_auto:"El tema de Home Assistant",ed_size:"Tamaño",ed_size_full:"Completo",ed_size_compact:"Compacto",ed_language:"Idioma",ed_language_auto:"Automático (tu perfil y, si no, el servidor)",ed_language_es:"Español",ed_language_en:"Inglés",ed_sections:"Qué muestra la tarjeta",ed_show_dial:"Dial de temperatura objetivo",ed_show_appointment:"Próxima cita",ed_show_heating:"Calentamiento",ed_show_boost_button:"Botón de boost",ed_show_actuator:"Actuador",ed_show_footer:"Coste y faltas de agua",ed_behaviour:"Comportamiento",ed_dial_readonly:"Dial solo de lectura (sin boost)",ed_animations:"Animaciones",ed_entities:"Entidades (opcional)",ed_entities_hint:"La tarjeta encuentra todas las entidades desde la entrada de TankWise. Rellena una solo para sustituirla."};function Ut(t){const e=(t||"").toLowerCase();return e.startsWith("es")||e.startsWith("en")}function Ot(t){return t.toLowerCase().startsWith("es")}function Dt(t){var e;return(null===(e=null==t?void 0:t.locale)||void 0===e?void 0:e.language)||(null==t?void 0:t.language)||void 0}function Ht(t,e){var i;if("es"===e||"en"===e)return e;const o=Dt(t);if(Ut(o))return o;const n=null===(i=null==t?void 0:t.config)||void 0===i?void 0:i.language;return Ut(n)?n:"en"}function Nt(t,e,i={}){var o,n;let s=null!==(n=null!==(o=(Ot(t)?Bt:zt)[e])&&void 0!==o?o:zt[e])&&void 0!==n?n:e;for(const[t,e]of Object.entries(i))s=s.replace(`{${t}}`,String(e));return s}function jt(t){return t in zt}function Lt(t,e,i=1){if(null==e||!Number.isFinite(e))return"—";const o=e.toFixed(i);return Ot(t)?o.replace(".",","):o}function Rt(t){const e=new Date(t),i=t=>String(t).padStart(2,"0");return`${i(e.getHours())}:${i(e.getMinutes())}`}const Wt=h`
  :host {
    display: block;
    --tw-bg: linear-gradient(165deg, #1a1e27 0%, #151821 100%);
    --tw-border: #262b37;
    --tw-radius: 22px;
    --tw-shadow: 0 12px 34px rgba(0, 0, 0, 0.32), inset 0 1px 0 rgba(255, 255, 255, 0.04);
    --tw-text: #eef1f6;
    --tw-muted: #8d96a6;
    --tw-tile: #11141b;
    --tw-tile-border: rgba(255, 255, 255, 0.035);
    --tw-track: #272c38;
    --tw-surface: #171a23;
    --tw-button: #222734;
    --tw-button-border: #323848;
    --tw-teal: #14b8a6;
    --tw-teal-soft: rgba(20, 184, 166, 0.14);
    --tw-amber: #f59e0b;
    --tw-amber-soft: rgba(245, 158, 11, 0.14);
    --tw-orange: #f97316;
    --tw-orange-soft: rgba(249, 115, 22, 0.15);
    --tw-red: #ef4444;
    --tw-red-soft: rgba(239, 68, 68, 0.15);
    --tw-blue: #3b82f6;
    --tw-blue-soft: rgba(59, 130, 246, 0.15);
    --tw-yellow: #facc15;
    --tw-yellow-soft: rgba(250, 204, 21, 0.13);
    --tw-grey-soft: rgba(141, 150, 166, 0.13);
    --tw-idle: #596177;
    --tw-font: var(
      --paper-font-body1_-_font-family,
      var(--ha-font-family-body, Inter, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif)
    );
    --tw-figures: "Space Grotesk", var(--tw-font);
  }
  :host([theme="auto"]) {
    --tw-bg: var(--ha-card-background, var(--card-background-color, #fff));
    --tw-border: var(--ha-card-border-color, var(--divider-color, #e0e0e0));
    --tw-radius: var(--ha-card-border-radius, 12px);
    --tw-shadow: var(--ha-card-box-shadow, none);
    --tw-text: var(--primary-text-color, #1c1c1c);
    --tw-muted: var(--secondary-text-color, #6b7280);
    --tw-tile: rgba(127, 127, 127, 0.09);
    --tw-tile-border: rgba(127, 127, 127, 0.1);
    --tw-track: rgba(127, 127, 127, 0.22);
    --tw-surface: var(--card-background-color, #fff);
    --tw-button: rgba(127, 127, 127, 0.12);
    --tw-button-border: rgba(127, 127, 127, 0.28);
    --tw-teal: #0d9488;
    --tw-amber: #d97706;
    --tw-orange: #ea580c;
    --tw-red: #dc2626;
    --tw-blue: #2563eb;
    --tw-yellow: #ca8a04;
    --tw-idle: rgba(127, 127, 127, 0.5);
  }
  ha-card {
    display: block;
    position: relative;
    overflow: hidden;
    box-sizing: border-box;
    height: 100%;
    padding: 18px;
    color: var(--tw-text);
    background: var(--tw-bg);
    border: 1px solid var(--tw-border);
    border-radius: var(--tw-radius);
    box-shadow: var(--tw-shadow);
    font-family: var(--tw-font);
    -webkit-font-smoothing: antialiased;
  }
  :host(.tw-narrow) ha-card {
    padding: 14px;
  }
  button {
    font: inherit;
    color: inherit;
    background: none;
    border: 0;
    padding: 0;
    margin: 0;
    cursor: pointer;
    text-align: inherit;
    -webkit-tap-highlight-color: transparent;
  }
  [role="button"] {
    cursor: pointer;
    -webkit-tap-highlight-color: transparent;
  }
  button:focus-visible,
  [role="button"]:focus-visible,
  .dial-ring:focus-visible {
    outline: 2px solid var(--tw-teal);
    outline-offset: 2px;
  }
  .message {
    padding: 28px 12px;
    text-align: center;
    color: var(--tw-muted);
  }
  .message b {
    display: block;
    color: var(--tw-text);
    margin-bottom: 4px;
  }
  .message code {
    display: block;
    margin-top: 8px;
    font-size: 12px;
    white-space: pre-wrap;
    word-break: break-word;
    color: var(--tw-red);
  }

  /* Header */
  .header {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr) auto;
    align-items: center;
    gap: 10px;
    margin-bottom: 12px;
  }
  .pills {
    display: flex;
    flex-wrap: wrap;
    justify-content: flex-end;
    gap: 6px;
  }
  .drop {
    width: 30px;
    height: 30px;
    border-radius: 10px;
    display: grid;
    place-items: center;
    color: var(--tw-amber);
    background: var(--tw-amber-soft);
  }
  .drop svg {
    width: 18px;
    height: 18px;
  }
  .title {
    font-size: 18px;
    font-weight: 650;
    letter-spacing: 0.01em;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .pill {
    display: inline-block;
    padding: 5px 11px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 650;
    line-height: 1.2;
    white-space: nowrap;
    color: var(--tw-muted);
    background: var(--tw-grey-soft);
  }
  .pill.teal {
    color: var(--tw-teal);
    background: var(--tw-teal-soft);
  }
  .pill.red {
    color: var(--tw-red);
    background: var(--tw-red-soft);
  }
  .pill.amber {
    color: var(--tw-amber);
    background: var(--tw-amber-soft);
  }
  .pill.orange {
    color: var(--tw-orange);
    background: var(--tw-orange-soft);
  }

  /* Main row: the tank and the figures */
  .main {
    display: grid;
    grid-template-columns: minmax(0, 0.82fr) minmax(0, 1fr);
    gap: 14px;
    align-items: center;
  }
  :host(.tw-narrow) .main {
    grid-template-columns: minmax(0, 0.74fr) minmax(170px, 1fr);
    gap: 8px;
  }
  :host(.tw-wide) .main {
    grid-template-columns: minmax(0, 1fr) minmax(0, 1.1fr);
    gap: 22px;
  }
  .tank-box {
    display: block;
    width: 100%;
    max-width: 250px;
    margin: 0 auto;
  }
  .tank {
    display: block;
    width: 100%;
    height: auto;
    overflow: visible;
  }
  .tank stop {
    transition: stop-color 1.4s ease;
  }
  .tank .pill text,
  .tank .tip text,
  .tank .comfort-label text,
  .tank .empty {
    font-family: var(--tw-figures);
    font-size: 11px;
    font-weight: 700;
  }
  .tank .empty {
    fill: #7b8494;
    font-weight: 600;
  }
  .tank .pill rect {
    stroke: rgba(0, 0, 0, 0.25);
    transition: fill 1.4s ease;
  }
  .tank .layer {
    fill: transparent;
    cursor: pointer;
  }
  .tank .port {
    fill: transparent;
    cursor: pointer;
  }
  .tank .inner {
    pointer-events: none;
  }
  .tank .inner .dip,
  .tank .inner .stub {
    fill: rgba(255, 255, 255, 0.14);
    stroke: rgba(255, 255, 255, 0.6);
    stroke-width: 0.9;
  }
  .tank .inner .baffle {
    fill: rgba(255, 255, 255, 0.72);
  }
  .tank .layer.selected {
    fill: rgba(255, 255, 255, 0.16);
    stroke: rgba(255, 255, 255, 0.85);
    stroke-width: 1;
  }
  .tank .comfort {
    stroke: #ffffff;
    stroke-width: 1.5;
    stroke-dasharray: 5 4;
    pointer-events: none;
  }
  .tank .comfort-label {
    pointer-events: none;
  }
  .tank .comfort-label rect {
    fill: rgba(8, 10, 16, 0.62);
  }
  .tank .comfort-label text {
    fill: #ffffff;
    font-size: 9.5px;
  }
  .tank .hatch,
  .tank .glass,
  .tank .sheen,
  .tank .ember,
  .tank .element {
    pointer-events: none;
  }
  .tank .tip rect {
    fill: rgba(8, 10, 16, 0.9);
    stroke: rgba(255, 255, 255, 0.3);
  }
  .tank .tip text {
    fill: #ffffff;
  }
  .tank .coil {
    fill: none;
    stroke: #717a8a;
    stroke-width: 4;
    stroke-linecap: round;
    stroke-linejoin: round;
  }
  .tank .element.on .coil {
    stroke: url(#tw-hot);
  }
  .tank .coil-glow {
    fill: none;
    stroke: #fb923c;
    stroke-width: 9;
    stroke-linecap: round;
    opacity: 0.9;
  }
  .tank .bubble {
    fill: rgba(255, 255, 255, 0.75);
    opacity: 0;
    animation: tw-bubble 3s ease-in infinite;
  }
  .tank .sheen {
    animation: tw-sheen 7s linear infinite;
  }
  .tank .coil-glow,
  .tank .ember {
    animation: tw-pulse 2.2s ease-in-out infinite;
  }
  @keyframes tw-bubble {
    0% {
      transform: translateY(0);
      opacity: 0;
    }
    15% {
      opacity: 0.8;
    }
    100% {
      transform: translateY(var(--tw-rise, -120px));
      opacity: 0;
    }
  }
  @keyframes tw-sheen {
    0% {
      transform: translateY(0);
    }
    100% {
      transform: translateY(var(--tw-travel, -300px));
    }
  }
  @keyframes tw-pulse {
    0%,
    100% {
      opacity: 0.6;
    }
    50% {
      opacity: 1;
    }
  }

  .side {
    display: grid;
    gap: 10px;
    min-width: 0;
    justify-items: stretch;
  }
  .liters {
    display: block;
    width: 100%;
    text-align: left;
  }
  .liters .figure {
    font-family: var(--tw-figures);
    font-size: 52px;
    font-weight: 700;
    line-height: 0.95;
    letter-spacing: -0.02em;
    font-variant-numeric: tabular-nums;
    transition: color 1.4s ease;
  }
  .liters .unit {
    font-size: 20px;
    font-weight: 600;
    margin-left: 4px;
    opacity: 0.85;
  }
  .liters .caption {
    display: block;
    margin-top: 4px;
    font-size: 12.5px;
    color: var(--tw-muted);
  }
  :host(.tw-narrow) .liters .figure {
    font-size: 46px;
  }
  .charge {
    display: block;
    width: 100%;
  }
  .charge .line {
    display: flex;
    justify-content: space-between;
    font-size: 12px;
    color: var(--tw-muted);
    margin-bottom: 5px;
  }
  .charge .line b {
    color: var(--tw-text);
    font-family: var(--tw-figures);
    font-weight: 650;
  }
  .bar {
    height: 8px;
    border-radius: 999px;
    background: var(--tw-track);
    overflow: hidden;
  }
  .bar > i {
    display: block;
    height: 100%;
    border-radius: 999px;
    background-image: linear-gradient(90deg, #14b8a6 0%, #f59e0b 62%, #ef4444 100%);
    background-repeat: no-repeat;
    transition: width 1s ease;
  }
  .bar.orange > i {
    background: var(--tw-orange);
  }
  .tiles {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 8px;
  }
  .tile {
    display: block;
    background: var(--tw-tile);
    border: 1px solid var(--tw-tile-border);
    border-radius: 14px;
    padding: 8px 10px;
    min-width: 0;
  }
  .tile .k {
    display: block;
    font-size: 11px;
    color: var(--tw-muted);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .tile .v {
    display: block;
    margin-top: 2px;
    font-family: var(--tw-figures);
    font-size: 17px;
    font-weight: 650;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }

  /* Dial: drawn at 150 x 140 and scaled to the width of its column. */
  .dial {
    --tw-dial-scale: 1.3;
    justify-self: center;
    width: 100%;
    max-width: 230px;
  }
  :host(.tw-narrow) .dial {
    --tw-dial-scale: 1.14;
  }
  :host(.tw-compact) .dial {
    --tw-dial-scale: 1;
  }
  .dial-box {
    position: relative;
    width: calc(150px * var(--tw-dial-scale));
    height: calc(140px * var(--tw-dial-scale));
    margin: 0 auto;
  }
  .dial-ring {
    position: absolute;
    left: 0;
    top: 0;
    width: calc(150px * var(--tw-dial-scale));
    height: calc(140px * var(--tw-dial-scale));
    border-radius: 50%;
  }
  .dial-ring svg {
    display: block;
    width: calc(150px * var(--tw-dial-scale));
    height: calc(140px * var(--tw-dial-scale));
    overflow: visible;
  }
  .dial.interactive .dial-ring {
    touch-action: none;
    cursor: grab;
  }
  .dial.dragging .dial-ring {
    cursor: grabbing;
  }
  .dial .track {
    fill: none;
    stroke: var(--tw-track);
    stroke-linecap: round;
  }
  .dial .ahead {
    fill: none;
    stroke: var(--tw-idle);
    stroke-linecap: round;
  }
  .dial .ahead.hot {
    stroke: #ef4444;
  }
  .dial .ahead-glow {
    fill: none;
    stroke: #ef4444;
    stroke-linecap: round;
    opacity: 0.75;
    animation: tw-pulse 2.2s ease-in-out infinite;
  }
  .dial .knob {
    fill: var(--tw-surface);
    stroke-width: 3;
  }
  .dial .knob-halo {
    opacity: 0.18;
  }
  .dial .knob-halo.hot {
    opacity: 0.32;
  }
  .dial-centre {
    position: absolute;
    left: 50%;
    top: calc(74px * var(--tw-dial-scale));
    width: calc(92px * var(--tw-dial-scale));
    height: calc(92px * var(--tw-dial-scale));
    margin: calc(-46px * var(--tw-dial-scale)) 0 0 calc(-46px * var(--tw-dial-scale));
    border-radius: 50%;
    display: grid;
    align-content: center;
    justify-items: center;
    text-align: center;
  }
  .dial-centre .cap {
    font-size: calc(9px * var(--tw-dial-scale));
    font-weight: 700;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    color: var(--tw-muted);
  }
  .dial-centre .big {
    font-family: var(--tw-figures);
    font-size: calc(31px * var(--tw-dial-scale));
    font-weight: 700;
    line-height: 1.08;
    letter-spacing: -0.02em;
    font-variant-numeric: tabular-nums;
  }
  .dial-centre .now {
    font-size: calc(11px * var(--tw-dial-scale));
    color: var(--tw-muted);
    font-variant-numeric: tabular-nums;
  }
  .step {
    position: absolute;
    top: calc(113px * var(--tw-dial-scale));
    width: calc(27px * var(--tw-dial-scale));
    height: calc(27px * var(--tw-dial-scale));
    border-radius: 50%;
    box-sizing: border-box;
    text-align: center;
    font-size: calc(18px * var(--tw-dial-scale));
    line-height: calc(24px * var(--tw-dial-scale));
    font-weight: 600;
    background: var(--tw-button);
    border: 1px solid var(--tw-button-border);
    color: var(--tw-text);
  }
  .step.minus {
    left: calc(38px * var(--tw-dial-scale));
  }
  .step.plus {
    left: calc(85px * var(--tw-dial-scale));
  }
  .step:active {
    transform: scale(0.94);
  }
  .owner {
    min-height: 26px;
    margin-top: 6px;
    display: grid;
    place-items: center;
    text-align: center;
    font-size: 12px;
    font-weight: 600;
    color: var(--tw-muted);
  }
  .owner.amber {
    color: var(--tw-amber);
  }
  .owner.hot {
    color: var(--tw-red);
  }
  .owner button {
    padding: 5px 11px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 650;
    white-space: nowrap;
    color: var(--tw-amber);
    background: var(--tw-amber-soft);
    border: 1px solid rgba(245, 158, 11, 0.35);
  }
  .owner .notice {
    line-height: 1.25;
  }
  .dial-centre .cap.boost {
    color: var(--tw-amber);
  }
  .owner button.danger {
    color: var(--tw-red);
    background: var(--tw-red-soft);
    border-color: rgba(239, 68, 68, 0.35);
  }

  /* Lower rows */
  .rows {
    display: grid;
    gap: 8px;
    margin-top: 14px;
  }
  .row {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr) auto;
    align-items: center;
    gap: 11px;
    width: 100%;
    box-sizing: border-box;
    background: var(--tw-tile);
    border: 1px solid var(--tw-tile-border);
    border-radius: 14px;
    padding: 10px 12px;
  }
  .row .icon {
    width: 34px;
    height: 34px;
    border-radius: 11px;
    display: grid;
    place-items: center;
    color: var(--tw-muted);
    background: var(--tw-grey-soft);
  }
  .row .icon svg {
    width: 19px;
    height: 19px;
  }
  .row .icon.teal {
    color: var(--tw-teal);
    background: var(--tw-teal-soft);
  }
  .row .icon.yellow {
    color: var(--tw-yellow);
    background: var(--tw-yellow-soft);
  }
  .row .icon.blue {
    color: var(--tw-blue);
    background: var(--tw-blue-soft);
  }
  .row .icon.amber {
    color: var(--tw-amber);
    background: var(--tw-amber-soft);
  }
  .row .icon.orange {
    color: var(--tw-orange);
    background: var(--tw-orange-soft);
  }
  .row .icon.red {
    color: var(--tw-red);
    background: var(--tw-red-soft);
  }
  .row .text {
    min-width: 0;
  }
  .row .first {
    display: block;
    font-size: 14px;
    font-weight: 620;
    line-height: 1.25;
  }
  .row .second {
    display: block;
    margin-top: 2px;
    font-size: 12px;
    color: var(--tw-muted);
    line-height: 1.3;
  }
  .boost-toggle {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 7px 12px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 650;
    line-height: 1.2;
    white-space: nowrap;
    cursor: pointer;
    color: var(--tw-amber);
    background: transparent;
    border: 1px solid rgba(245, 158, 11, 0.55);
    transition:
      background 0.15s,
      color 0.15s,
      opacity 0.15s;
  }
  .boost-toggle svg {
    width: 14px;
    height: 14px;
    flex: none;
  }
  .boost-toggle.on {
    color: #1b1300;
    background: var(--tw-amber);
    border-color: var(--tw-amber);
  }
  .boost-toggle.waiting {
    opacity: 0.5;
    cursor: progress;
  }
  :host(.tw-narrow) .boost-toggle {
    padding: 6px 9px;
  }
  .row .bar {
    margin-top: 7px;
    height: 6px;
  }
  .row .percent {
    font-family: var(--tw-figures);
    font-size: 17px;
    font-weight: 650;
    font-variant-numeric: tabular-nums;
    color: var(--tw-orange);
  }
  .row .percent.zero {
    color: var(--tw-muted);
  }
  .footer {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    gap: 10px;
    align-items: center;
    margin-top: 12px;
    padding: 0 4px;
    font-size: 12.5px;
    color: var(--tw-muted);
  }
  .footer b {
    color: var(--tw-text);
    font-family: var(--tw-figures);
    font-weight: 650;
    font-size: 14px;
    margin-left: 3px;
  }
  .footer .shortages {
    justify-self: end;
    text-align: right;
  }
  .footer .shortages.some {
    color: var(--tw-orange);
    font-weight: 650;
  }

  /* Compact */
  :host(.tw-compact) .tiles,
  :host(.tw-compact) .row .second,
  :host(.tw-compact) .liters .caption {
    display: none;
  }
  :host(.tw-compact) .liters .figure {
    font-size: 40px;
  }
  :host(.tw-compact) .tank-box {
    max-width: 150px;
  }
  :host(.tw-compact) .rows {
    margin-top: 10px;
    gap: 6px;
  }
  :host(.tw-compact) .row {
    padding: 7px 10px;
  }
  :host(.tw-compact) .row .icon {
    width: 28px;
    height: 28px;
    border-radius: 9px;
  }
  :host(.tw-compact) .header {
    margin-bottom: 6px;
  }
  :host(.tw-compact) .side {
    gap: 7px;
  }

  /* No motion */
  :host(.tw-still) .tank .bubble,
  :host(.tw-still) .tank .sheen,
  :host(.tw-still) .tank .coil-glow,
  :host(.tw-still) .tank .ember,
  :host(.tw-still) .dial .ahead-glow {
    animation: none;
  }
  :host(.tw-still) .tank .sheen {
    display: none;
  }
  /* Still bubbles, each one at a height of its way up. */
  :host(.tw-still) .tank .bubble {
    opacity: 0.55;
    transform: translateY(calc(var(--tw-rise, -120px) * var(--tw-at, 0.5)));
  }
  :host(.tw-still) .tank stop,
  :host(.tw-still) .bar > i {
    transition: none;
  }
  @media (prefers-reduced-motion: reduce) {
    .tank .sheen {
      animation: none;
      display: none;
    }
    .tank .bubble {
      animation: none;
      opacity: 0.55;
      transform: translateY(calc(var(--tw-rise, -120px) * var(--tw-at, 0.5)));
    }
    .tank .coil-glow,
    .tank .ember,
    .dial .ahead-glow {
      animation: none;
    }
    .tank stop,
    .bar > i {
      transition: none;
    }
  }
`;function It(t){return null===t?0:Math.max(44,6.4*t.length+16)}function Ft(t,e,i,o,n){const s=It(i);return K`<g class="pill ${n}">
    <rect x=${t-s/2} y=${e} width=${s} height=${20} rx=${10} fill=${o}></rect>
    <text x=${t} y=${e+14} text-anchor="middle" fill=${function(t){const e=e=>parseInt(t.slice(1+2*e,3+2*e),16);return(.299*e(0)+.587*e(1)+.114*e(2))/255>.58?"#10131a":"#ffffff"}(o)}>${i}</text>
  </g>`}function Gt(t){return 5.6*Math.max(...t.map(t=>t.length))+12}function qt(t,e,i,o,n,s,a,r){const l=Math.min(i-9,o-n/2-2),c=Math.max(i+9,o+n/2+2);return K`<rect
    class="port ${t}"
    x=${l}
    y=${s}
    width=${c-l}
    height=${a-s}
    @click=${t=>{t.stopPropagation(),r()}}
  ><title>${e}</title></rect>`}function Vt(t){const{width:e,height:i}=function(t){const e=At(1.4+.012*((Number.isFinite(t)&&t>0?t:100)-50),1.25,2.8),i=Math.min(250,Math.sqrt(25e3*e));return{width:i/e,height:i}}(t.volume),o=86,n=o-e/2,s=10+(250-i)/2,a=Math.min(.36*e,40),r=n+8,l=s+8,c=e-16,d=i-16,h=Math.max(a-8,6),u=l+d,p=t.layers.filter(t=>Number.isFinite(t.volume_l)&&t.volume_l>0&&Number.isFinite(t.temperature)),_=p.reduce((t,e)=>t+e.volume_l,0),g=p.length>0&&_>0,f=g?p[p.length-1].temperature:null,m=null===f?"#5b6474":wt(f);let w=0;const b=p.map((t,e)=>{const i=w/_;w+=t.volume_l;return{index:e,layer:t,start:i,end:w/_,color:wt(t.temperature)}}),v=g&&null!==t.boundary&&t.boundary>.005&&t.boundary<.995?t.boundary:null,$=null===v?0:u-d*v,y=At(.36*c,28,40),x=o-y,k=o+y,A=null===t.outlet?null:`${Lt(t.lang,t.outlet,1)}°`,C=null===t.inlet?null:`${Lt(t.lang,t.inlet,1)}°`,E=It(A),M=It(C),S=Math.max(y,(E+M)/4+3),T=s+i-6,P=s+i+20,z=P+4,B=Math.max(0,y+2.5-(c/2-h)),U=l+(h-Math.sqrt(Math.max(0,h*h-B*B)))+8,O=u-16,D=Math.min(7,(y-5.5-6)/3),H=u-1,N=H-26,j=`M${o-3*D} ${H}V${N}a${D} ${D} 0 0 1 ${2*D} 0V${H-9}a${D} ${D} 0 0 0 ${2*D} 0V${N}a${D} ${D} 0 0 1 ${2*D} 0V${H}`,L=-Math.round(.62*d),R=b.find(e=>e.index===t.selected),W=R?Nt(t.lang,"layer",{temperature:Lt(t.lang,R.layer.temperature,1),liters:Lt(t.lang,R.layer.volume_l,R.layer.volume_l%1?1:0)}):"",I=Math.max(84,6.2*W.length+18),F=r+c-4,G=function(t,e){const i=t.indexOf(" ");return i<0||Gt([t])<=e?[t]:[t.slice(0,i),t.slice(i+1)]}(Nt(t.lang,"comfort_line",{temperature:Lt(t.lang,t.comfort,0)}),F-(x+2.5+4)),q=Gt(G),V=11*G.length+4,Y=Math.max(4,h-Math.sqrt(Math.max(0,h*h-(h-4+1)**2))),Z=At($-4-V<l+Y?$+4:$-4-V,l+Y,u-Y-V),X=R?At(u-d*((R.start+R.end)/2)-11,l+4,u-26):0;return J`<svg
    class="tank ${t.heating?"heating":""}"
    viewBox="0 0 ${172} ${314}"
    role="img"
    aria-label=${`${Nt(t.lang,"title")} ${Math.round(t.volume)} L`}
    data-layers=${b.length}
    data-ratio=${(i/e).toFixed(2)}
  >
    <defs>
      <linearGradient id="tw-steel" x1="0" y1="0" x2="1" y2="0">
        <stop offset="0" stop-color="#2b313d"></stop>
        <stop offset="0.1" stop-color="#6f7989"></stop>
        <stop offset="0.27" stop-color="#d5dbe4"></stop>
        <stop offset="0.4" stop-color="#9aa4b3"></stop>
        <stop offset="0.62" stop-color="#4d5565"></stop>
        <stop offset="0.82" stop-color="#7a8494"></stop>
        <stop offset="0.93" stop-color="#454c5a"></stop>
        <stop offset="1" stop-color="#232832"></stop>
      </linearGradient>
      <linearGradient id="tw-shade" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stop-color="#ffffff" stop-opacity="0.22"></stop>
        <stop offset="0.18" stop-color="#ffffff" stop-opacity="0"></stop>
        <stop offset="0.8" stop-color="#000000" stop-opacity="0"></stop>
        <stop offset="1" stop-color="#000000" stop-opacity="0.38"></stop>
      </linearGradient>
      <pattern id="tw-brush" width="200" height="3" patternUnits="userSpaceOnUse">
        <rect width="200" height="1" fill="#ffffff" opacity="0.07"></rect>
        <rect y="1.6" width="200" height="0.7" fill="#000000" opacity="0.1"></rect>
      </pattern>
      <pattern
        id="tw-hatch"
        width="7"
        height="7"
        patternUnits="userSpaceOnUse"
        patternTransform="rotate(45)"
      >
        <rect width="3" height="7" fill="#05070c" opacity="0.42"></rect>
      </pattern>
      <linearGradient id="tw-water" gradientUnits="userSpaceOnUse" x1="0" y1=${u} x2="0" y2=${l}>
        ${b.map((t,e)=>K`<stop
              offset=${0===e?0:e===b.length-1?1:(t.start+t.end)/2}
              style="stop-color:${t.color}"
            ></stop>`)}
      </linearGradient>
      <linearGradient id="tw-glass" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stop-color="#ffffff" stop-opacity="0.5"></stop>
        <stop offset="0.5" stop-color="#ffffff" stop-opacity="0.18"></stop>
        <stop offset="1" stop-color="#ffffff" stop-opacity="0.04"></stop>
      </linearGradient>
      <linearGradient id="tw-depth" x1="0" y1="0" x2="1" y2="0">
        <stop offset="0" stop-color="#000000" stop-opacity="0.34"></stop>
        <stop offset="0.22" stop-color="#000000" stop-opacity="0"></stop>
        <stop offset="0.7" stop-color="#000000" stop-opacity="0"></stop>
        <stop offset="1" stop-color="#000000" stop-opacity="0.42"></stop>
      </linearGradient>
      <linearGradient id="tw-sheen" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stop-color="#ffffff" stop-opacity="0"></stop>
        <stop offset="0.5" stop-color="#ffffff" stop-opacity="0.2"></stop>
        <stop offset="1" stop-color="#ffffff" stop-opacity="0"></stop>
      </linearGradient>
      <linearGradient id="tw-hot" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stop-color="#fde68a"></stop>
        <stop offset="1" stop-color="#f97316"></stop>
      </linearGradient>
      <radialGradient id="tw-ember" cx="0.5" cy="0.9" r="0.6">
        <stop offset="0" stop-color="#fb923c" stop-opacity="0.75"></stop>
        <stop offset="1" stop-color="#fb923c" stop-opacity="0"></stop>
      </radialGradient>
      <filter id="tw-glow" x="-60%" y="-60%" width="220%" height="220%">
        <feGaussianBlur stdDeviation="4"></feGaussianBlur>
      </filter>
      <clipPath id="tw-window">
        <rect x=${r} y=${l} width=${c} height=${d} rx=${h}></rect>
      </clipPath>
    </defs>

    <!-- Pipes, both under the bottom cap: hot outlet on the left, cold inlet on the right. -->
    <g class="pipes">
      <g class="pipe outlet">
        <rect x=${x-5} y=${T} width="10" height=${P-T} fill="url(#tw-steel)"></rect>
        <rect x=${x-8} y=${s+i-1} width="16" height="5" rx="1.5" fill="url(#tw-steel)"></rect>
      </g>
      <g class="pipe inlet">
        <rect x=${k-5} y=${T} width="10" height=${P-T} fill="url(#tw-steel)"></rect>
        <rect x=${k-8} y=${s+i-1} width="16" height="5" rx="1.5" fill="url(#tw-steel)"></rect>
      </g>
    </g>

    <!-- Wall brackets and shell. -->
    <ellipse class="shadow" cx=${o} cy=${s+i+3} rx=${.46*e} ry="5" fill="#000000" opacity="0.28"></ellipse>
    <rect class="shell" x=${n} y=${s} width=${e} height=${i} rx=${a} fill="url(#tw-steel)"></rect>
    <rect x=${n} y=${s} width=${e} height=${i} rx=${a} fill="url(#tw-brush)"></rect>
    <rect x=${n} y=${s} width=${e} height=${i} rx=${a} fill="url(#tw-shade)"></rect>
    <rect
      x=${n+.5}
      y=${s+.5}
      width=${e-1}
      height=${i-1}
      rx=${a}
      fill="none"
      stroke="#ffffff"
      stroke-opacity="0.16"
    ></rect>

    <!-- The inside, through the wall. -->
    <rect class="window" x=${r} y=${l} width=${c} height=${d} rx=${h} fill="#0c0f15"></rect>
    <g clip-path="url(#tw-window)">
      ${g?K`<rect class="water" x=${r} y=${l} width=${c} height=${d} fill="url(#tw-water)"></rect>`:K`<rect x=${r} y=${l} width=${c} height=${d} fill="#1c212b"></rect>
            <text class="empty" x=${o} y=${l+d/2} text-anchor="middle">${Nt(t.lang,"no_profile")}</text>`}
      ${null!==v?K`<rect class="hatch" x=${r} y=${$} width=${c} height=${u-$} fill="url(#tw-hatch)"></rect>`:Q}
      ${t.heating?K`<ellipse class="ember" cx=${o} cy=${u-8} rx=${.6*c} ry="46" fill="url(#tw-ember)"></ellipse>`:Q}
      <rect x=${r} y=${l} width=${c} height=${d} fill="url(#tw-depth)"></rect>
      ${g?K`<rect class="sheen" x=${r} y=${u} width=${c} height="70" fill="url(#tw-sheen)" style="--tw-travel:${-(d+70)}px"></rect>`:Q}

      <!-- Heating element. -->
      <g class="element ${t.heating?"on":"off"}">
        ${t.heating?K`<path d=${j} class="coil-glow" filter="url(#tw-glow)"></path>`:Q}
        <path d=${j} class="coil"></path>
        ${t.heating?[-19,-11,-3,5,12,19,0].map((t,e)=>K`<circle
                  class="bubble"
                  cx=${o+t}
                  cy=${N-2}
                  r=${1.4+e%3*.6}
                  style="--tw-rise:${L+7*e}px;--tw-at:${(.12+5*e%7*.13).toFixed(2)};animation-delay:${(.43*e).toFixed(2)}s;animation-duration:${(2.6+e%4*.5).toFixed(1)}s"
                ></circle>`):Q}
      </g>

      <!-- Glass highlight on the left of the water. -->
      <rect
        class="glass"
        x=${r+.09*c}
        y=${l+8}
        width=${Math.max(6,.13*c)}
        height=${d-16}
        rx=${Math.max(3,.065*c)}
        fill="url(#tw-glass)"
      ></rect>
      <rect x=${r+.27*c} y=${l+14} width="2" height=${.42*d} rx="1" fill="#ffffff" opacity="0.2"></rect>

      <!-- Dip tube of the outlet, up to the top cap, and the short inlet with its baffle. -->
      <g class="inner">
        <rect
          class="dip"
          x=${x-2.5}
          y=${U}
          width=${5}
          height=${u-U+2}
          rx=${2.5}
        ></rect>
        <rect class="stub" x=${k-2.5} y=${O} width=${5} height=${u-O+2} rx="1"></rect>
        <rect class="baffle" x=${k-5.5} y=${O-5} width=${11} height="2.4" rx="1.2"></rect>
      </g>

      ${b.map(e=>K`<rect
            class="layer ${e.index===t.selected?"selected":""}"
            x=${r}
            y=${u-d*e.end}
            width=${c}
            height=${d*(e.end-e.start)}
            data-index=${e.index}
            @click=${i=>{i.stopPropagation(),t.onLayer(e.index)}}
          ></rect>`)}

      ${null!==v?K`<line class="comfort" x1=${r} x2=${r+c} y1=${$} y2=${$}></line>
            <g class="comfort-label" data-lines=${G.length}>
              <rect x=${F-q} y=${Z} width=${q} height=${V} rx="7.5"></rect>
              ${G.map((t,e)=>K`<text x=${F-q/2} y=${Z+11+11*e} text-anchor="middle">${t}</text>`)}
            </g>`:Q}
    </g>
    <rect x=${r} y=${l} width=${c} height=${d} rx=${h} fill="none" stroke="#05070b" stroke-opacity="0.75" stroke-width="1.5"></rect>

    <!-- Seams of the caps. -->
    <path
      d="M${n+1} ${s+.92*a}h${7}M${n+e-8} ${s+.92*a}h${7}M${n+1} ${s+i-.92*a}h${7}M${n+e-8} ${s+i-.92*a}h${7}"
      stroke="#0b0e14"
      stroke-opacity="0.55"
      stroke-width="1.2"
    ></path>

    ${A?Ft(o-S,z,A,m,"outlet"):Q}
    ${C?Ft(o+S,z,C,bt,"inlet"):Q}
    ${qt("outlet",Nt(t.lang,"outlet"),x,o-S,E,s+i+1,A?z+20+2:P+2,t.onOutlet)}
    ${qt("inlet",Nt(t.lang,"inlet"),k,o+S,M,s+i+1,C?z+20+2:P+2,t.onInlet)}

    ${R?K`<g class="tip" pointer-events="none">
          <rect x=${o-I/2} y=${X} width=${I} height="22" rx="11"></rect>
          <text x=${o} y=${X+15} text-anchor="middle">${W}</text>
        </g>`:Q}
  </svg>`}function Yt(t){"Enter"!==t.key&&" "!==t.key||(t.preventDefault(),t.currentTarget.click())}const Jt={drop:J`<svg viewBox="0 0 24 24" fill="currentColor">
    <path d="M12 2.5c-3.6 4.4-6 7.6-6 11a6 6 0 0 0 12 0c0-3.4-2.4-6.6-6-11z"></path>
  </svg>`,clock:J`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
    <circle cx="12" cy="12" r="8.5"></circle>
    <path d="M12 7.500V12l3 2"></path>
  </svg>`,sun:J`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
    <circle cx="12" cy="12" r="4" fill="currentColor"></circle>
    <path d="M12 2.500v2.500M12 19v2.500M2.5 12H5M19 12h2.500M5.3 5.3 7 7M17 17l1.7 1.700M18.7 5.3 17 7M7 17l-1.7 1.7"></path>
  </svg>`,bolt:J`<svg viewBox="0 0 24 24" fill="currentColor">
    <path d="M13 2 4.5 13.500H11L10 22l8.5-11.500H12z"></path>
  </svg>`,flame:J`<svg viewBox="0 0 24 24" fill="currentColor">
    <path d="M12 2c1 3.5 5 5.5 5 10.500a5 5 0 0 1-10 0c0-1.8.800-3 1.7-4 .300 1.6 1.2 2.4 2 2.600C10.3 8.5 10.5 5 12 2z"></path>
  </svg>`,plug:J`<svg viewBox="0 0 24 24" fill="currentColor">
    <path d="M9 2v5H7v4a5 5 0 0 0 4 4.900V20h2v-4.100A5 5 0 0 0 17 11V7h-2V2h-2v5h-2V2z"></path>
  </svg>`,rocket:J`<svg viewBox="0 0 24 24" fill="currentColor">
    <path d="M13.1 2.6c3.3-.9 6.2-.7 8 .3.9 1.800 1.2 4.700.3 8-.700 2.500-2.600 4.800-5.400 6.600l.2 3.300-3.700 1.700-1.100-3.300-3-3-3.300-1.100 1.700-3.700 3.300.2c1.800-2.800 4.100-4.700 6.600-5.400zm2.400 4a2 2 0 1 0 0 4 2 2 0 0 0 0-4zM5.600 15.800c1.200.1 2.500 1.400 2.600 2.600-.900 1.700-2.800 2.500-5.200 2.600.100-2.400.900-4.300 2.600-5.200z"></path>
  </svg>`,tune:J`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
    <path d="M4 7h8M17 7h3M4 17h3M12 17h8"></path>
    <circle cx="14.5" cy="7" r="2.3"></circle>
    <circle cx="9.5" cy="17" r="2.3"></circle>
  </svg>`};class Kt extends _t{constructor(){super(...arguments),this.countdownMs=3e3,this._failed=!1,this._layer=null,this._pending=null,this._dragging=!1,this._deadline=null,this._sent=null,this._offerCancel=!1,this._tick=0,this._lockedUntil=null,this._notice=null,this._loading=!1,this._retryAt=0,this._lockedFrom=null,this._toggleBoost=t=>{t.stopPropagation();const e=this.hass;if(!e||this._locked||!this._canBoost)return;const i=this._boostActive;this._offerCancel=!1,this._notice=null,this._lock(),Promise.resolve(i?this._stopBoost(e):this._startBoost(e)).catch(t=>{console.error("TankWise: the boost could not be switched",t),this._unlock()})},this._pointerDown=t=>{if(this._readonly||"mouse"===t.pointerType&&0!==t.button)return;const e=this._dialPoint(t);if(!e)return;const i=Pt(this._range(),e[0],e[1],!1);if(null!==i){t.preventDefault();try{t.currentTarget.setPointerCapture(t.pointerId)}catch{}this._stopTimer(),this._deadline=null,this._sent=null,this._offerCancel=!1,this._dragging=!0,this._pending=i}},this._pointerMove=t=>{if(!this._dragging)return;const e=this._dialPoint(t);if(!e)return;const i=Pt(this._range(),e[0],e[1],!0);null!==i&&(this._pending=i)},this._pointerUp=t=>{if(this._dragging){this._dragging=!1;try{t.currentTarget.releasePointerCapture(t.pointerId)}catch{}this._startCountdown()}},this._pointerCancel=()=>{this._dragging&&(this._dragging=!1,this._cancelCountdown())},this._keyDown=t=>{var e,i;if(this._readonly)return;const o=this._range();switch(t.key){case"ArrowUp":case"ArrowRight":this._nudge(1);break;case"ArrowDown":case"ArrowLeft":this._nudge(-1);break;case"PageUp":this._nudge(5);break;case"PageDown":this._nudge(-5);break;case"Home":this._nudge(Math.ceil(o.minimum)-Math.round(null!==(e=this._shownTarget())&&void 0!==e?e:o.minimum));break;case"End":this._nudge(Math.floor(o.maximum)-Math.round(null!==(i=this._shownTarget())&&void 0!==i?i:o.maximum));break;case"Escape":if(null===this._deadline)return;this._cancelCountdown();break;case"Enter":if(null===this._deadline)return;this._fire();break;default:return}t.preventDefault()},this._cancelCountdown=()=>{this._stopTimer(),this._deadline=null,this._pending=null,this._sent=null},this._cancelBoost=()=>{this._offerCancel=!1,window.clearTimeout(this._offerTimer),this.hass&&this._canBoost&&!this._locked&&(this._lock(),Promise.resolve(this._stopBoost(this.hass)).catch(t=>{console.error("TankWise: the boost could not be cancelled",t),this._unlock()}))},this._centre=()=>{if(this._boostActive&&!this._readonly&&this._canBoost)return this._offerCancel=!this._offerCancel,window.clearTimeout(this._offerTimer),void(this._offerCancel&&(this._offerTimer=window.setTimeout(()=>this._offerCancel=!1,6e3)));this._moreInfo(this._eid("target_temperature"))},this._selectLayer=t=>{window.clearTimeout(this._tipTimer),this._layer!==t?(this._layer=t,this._tipTimer=window.setTimeout(()=>this._layer=null,4e3)):this._layer=null}}static getConfigElement(){return document.createElement("tankwise-card-editor")}static getStubConfig(){return{}}setConfig(t){if(!t)throw new Error("Invalid configuration");this._config={...t}}getCardSize(){var t;return"compact"===(null===(t=this._config)||void 0===t?void 0:t.size)?7:10}getGridOptions(){return{columns:12,min_columns:6,rows:"auto",min_rows:5}}get _lang(){var t;return Ht(this.hass,null===(t=this._config)||void 0===t?void 0:t.language)}connectedCallback(){super.connectedCallback(),"ResizeObserver"in window&&!this._sizer&&(this._sizer=new ResizeObserver(t=>{const e=t[0].contentRect.width;e&&(this.classList.toggle("tw-narrow",e<=400),this.classList.toggle("tw-wide",e>=620))}),this._sizer.observe(this))}disconnectedCallback(){super.disconnectedCallback(),this._sizer&&(this._sizer.disconnect(),this._sizer=void 0),this._stopTimer(),window.clearTimeout(this._tipTimer),window.clearTimeout(this._offerTimer),window.clearTimeout(this._lockTimer),window.clearTimeout(this._noticeTimer),this._lockedUntil=null,this._notice=null,this._deadline=null,this._pending=null,this._sent=null,this._dragging=!1}willUpdate(t){if(t.has("_config")){const t=this._config,e="auto"===(null==t?void 0:t.theme)?"auto":"glass";this.getAttribute("theme")!==e&&this.setAttribute("theme",e),this.classList.toggle("tw-compact","compact"===(null==t?void 0:t.size)),this.classList.toggle("tw-still",!1===(null==t?void 0:t.animations))}if(this._maybeLoad(),this._followBoost(),null!==this._sent&&null!==this._pending){const t=this._boostActive?this._boostTarget():null;null!==t&&Math.abs(t-this._pending)<.5&&(this._pending=null,this._sent=null)}}shouldUpdate(t){var e,i;if(t.size>1||!t.has("hass"))return!0;const o=t.get("hass");if(!o||!this.hass||!this._tank)return!0;const n=null===(e=this._config)||void 0===e?void 0:e.language;if(Ht(o,n)!==Ht(this.hass,n)||Dt(o)!==Dt(this.hass))return!0;const s=[...Object.values(this._tank.entities),...Object.values((null===(i=this._config)||void 0===i?void 0:i.entities)||{})],a=this._entity("actuator");a&&s.push(a.attributes.entity_id);for(const t of s)if(t&&o.states[t]!==this.hass.states[t])return!0;return!1}_maybeLoad(){if(!this.hass||!this._config||this._loading)return;const t=this._config.entry_id||null;this._tank&&this._loadedEntry===t||this._failed&&this._loadedEntry===t&&Date.now()<this._retryAt||(this._loading=!0,this._loadedEntry=t,function(t,e){const i={type:"tankwise_heater/config"};return e&&(i.entry_id=e),t.callWS(i)}(this.hass,t||void 0).then(t=>{this._tank=t,this._failed=!1}).catch(()=>{this._tank=void 0,this._failed=!0,this._retryAt=Date.now()+3e4,window.setTimeout(()=>this.requestUpdate(),30100)}).finally(()=>{this._loading=!1}))}_eid(t){var e,i,o;return(null===(i=null===(e=this._config)||void 0===e?void 0:e.entities)||void 0===i?void 0:i[t])||(null===(o=this._tank)||void 0===o?void 0:o.entities[t])}_entity(t){return $t(this.hass,this._eid(t))}_value(t){return function(t,e){const i=$t(t,e);return i?yt(i.state):null}(this.hass,this._eid(t))}_moreInfo(t){t&&this.dispatchEvent(new CustomEvent("hass-more-info",{detail:{entityId:t},bubbles:!0,composed:!0}))}_open(t){return()=>this._moreInfo(this._eid(t))}_openPort(t){return()=>this._moreInfo(this._eid(t)||this._eid("tank_temperature"))}get _readonly(){var t;return!0===(null===(t=this._config)||void 0===t?void 0:t.dial_readonly)||!this._eid("boost_target")}_range(){var t,e,i;const o=this._entity("target_temperature"),n=null!==(t=yt(null==o?void 0:o.attributes.minimum))&&void 0!==t?t:30,s=null!==(i=null!==(e=this._value("max_temperature"))&&void 0!==e?e:yt(null==o?void 0:o.attributes.maximum))&&void 0!==i?i:72;return{minimum:n,maximum:Math.max(s,n+1)}}_boostEntity(){return this._entity("boost_switch")||this._entity("boost_active")}get _boostActive(){var t;const e=this._boostEntity();if(e&&("on"===e.state||"off"===e.state))return"on"===e.state;const i=xt(this.hass,this._eid("boost_active"));return null!==i?i:"boost"===(null===(t=this._entity("target_temperature"))||void 0===t?void 0:t.attributes.source)}_boostTarget(){var t;const e=yt(null===(t=this._boostEntity())||void 0===t?void 0:t.attributes.target_temperature);if(null!==e)return e;const i=this._entity("target_temperature");return i&&"boost"===i.attributes.source?yt(i.state):null}_shownTarget(){if(null!==this._pending)return this._pending;if(this._boostActive){const t=this._boostTarget();if(null!==t)return t}return this._value("target_temperature")}get _canBoost(){return Boolean(this._eid("boost_switch")||this._eid("boost")&&this._eid("cancel_boost"))}get _locked(){return null!==this._lockedUntil&&Date.now()<this._lockedUntil}_followBoost(){var t,e;const i=this._boostEntity();if(!i)return;const o=null!==(t=i.attributes.end)&&void 0!==t?t:null,n=!(void 0===this._seenEnd)&&o!==this._seenEnd;this._seenEnd=o,null===this._lockedUntil||i.state===this._lockedFrom&&!n||this._unlock(),n&&"skipped_already_hot"===i.attributes.end_reason&&(this._stopTimer(),this._deadline=null,this._pending=null,this._sent=null,this._notice=null!==(e=yt(i.attributes.end_temperature))&&void 0!==e?e:this._value("tank_temperature"),window.clearTimeout(this._noticeTimer),this._noticeTimer=window.setTimeout(()=>this._notice=null,8e3))}_lock(){var t,e;this._lockedFrom=null!==(e=null===(t=this._boostEntity())||void 0===t?void 0:t.state)&&void 0!==e?e:null,this._lockedUntil=Date.now()+5e3,window.clearTimeout(this._lockTimer),this._lockTimer=window.setTimeout(()=>this._unlock(),5e3)}_unlock(){window.clearTimeout(this._lockTimer),this._lockedUntil=null}_startBoost(t){const e=this._eid("boost_switch");if(e)return t.callService("switch","turn_on",{entity_id:e});const i=this._eid("boost");return i?t.callService("button","press",{entity_id:i}):Promise.resolve()}_stopBoost(t){const e=this._eid("boost_switch");if(e)return t.callService("switch","turn_off",{entity_id:e});const i=this._eid("cancel_boost");return i?t.callService("button","press",{entity_id:i}):Promise.resolve()}_dialPoint(t){const e=this.renderRoot.querySelector(".dial-ring svg");if(!e)return null;const i=e.getBoundingClientRect();return i.width&&i.height?[(t.clientX-i.left)/i.width*150,(t.clientY-i.top)/i.height*140]:null}_nudge(t){var e,i;if(this._readonly)return;const o=this._range(),n=null!==(i=null!==(e=this._shownTarget())&&void 0!==e?e:this._value("tank_temperature"))&&void 0!==i?i:o.minimum;this._pending=At(Math.round(n)+t,Math.ceil(o.minimum),Math.floor(o.maximum)),this._sent=null,this._offerCancel=!1,this._startCountdown()}_startCountdown(){null!==this._pending&&(this._deadline=Date.now()+this.countdownMs,this._stopTimer(),this._timer=window.setInterval(()=>{null!==this._deadline&&Date.now()>=this._deadline?this._fire():null!==this._sent&&Date.now()>=this._sent?(this._sent=null,this._pending=null,this._stopTimer()):null!==this._deadline?this._tick++:null===this._sent&&this._stopTimer()},100))}_stopTimer(){void 0!==this._timer&&(window.clearInterval(this._timer),this._timer=void 0)}_fire(){const t=this.hass,e=this._pending;this._deadline=null;const i=this._eid("boost_target");if(!t||null===e||!i)return void this._cancelCountdown();const o=this._boostActive;this._sent=Date.now()+8e3,this._notice=null,Promise.resolve(t.callService("number","set_value",{entity_id:i,value:e})).then(()=>o?void 0:this._startBoost(t)).catch(t=>{console.error("TankWise: the boost could not be started",t),this._cancelCountdown()})}render(){try{const t=this._renderCard();return this._lastError=void 0,t}catch(t){const e=t instanceof Error?t.message:String(t);return e!==this._lastError&&(this._lastError=e,console.error("TankWise: the card could not be drawn",t)),J`<ha-card>
        <div class="message">
          <b>${Nt(this._lang,"render_error")}</b>
          <code>${e}</code>
        </div>
      </ha-card>`}}_renderCard(){var t,e,i,o,n;const s=this._lang,a=this._config;if(!a||!this.hass)return J``;if(!this._tank)return J`<ha-card>
        <div class="message">
          ${this._failed?J`<b>${Nt(s,"error")}</b>${Nt(s,"error_hint")}`:Nt(s,"loading")}
        </div>
      </ha-card>`;const r=this._tank,l=this._entity("tank_temperature"),c=(null==l?void 0:l.attributes)||{},d=Array.isArray(c.layers)?c.layers:[],h=d.length?yt(d[d.length-1].temperature):null,u=null===h?null:wt(h),p=null!==(e=null!==(t=yt(c.tank_volume_l))&&void 0!==t?t:yt(r.volume))&&void 0!==e?e:100,_=l?yt(l.state):null,g=this._entity("target_temperature"),f=!0===(null==g?void 0:g.attributes.heating),m=[!1!==a.show_appointment?this._renderAppointment(s):Q,!1!==a.show_heating?this._renderHeating(s,g):Q,!1!==a.show_actuator?this._renderActuator(s):Q].filter(t=>t!==Q);return J`<ha-card>
      <div class="header">
        <span class="drop">${Jt.drop}</span>
        <span class="title">${a.title||Nt(s,"title")}</span>
        <span class="pills">${this._renderProbe(s)}${this._renderMode(s)}</span>
      </div>
      <div class="main">
        <div class="tank-box" @click=${this._open("tank_temperature")}>
          ${Vt({layers:d,volume:p,boundary:yt(c.comfort_boundary_height),comfort:null!==(i=yt(c.comfort_temperature))&&void 0!==i?i:38,outlet:null!==(o=yt(c.outlet_temperature))&&void 0!==o?o:this._value("outlet_temperature"),inlet:null!==(n=yt(c.inlet_temperature))&&void 0!==n?n:this._value("mains_water_temperature"),heating:f,selected:this._layer,lang:s,onLayer:this._selectLayer,onOutlet:this._openPort("outlet_temperature"),onInlet:this._openPort("mains_water_temperature")})}
        </div>
        <div class="side">
          ${this._renderFigures(s,_,p,c,u)}
          ${!1!==a.show_dial?this._renderDial(s,_,g,f):Q}
        </div>
      </div>
      ${m.length?J`<div class="rows">${m}</div>`:Q}
      ${!1!==a.show_footer?this._renderFooter(s):Q}
    </ha-card>`}_renderProbe(t){const e=this._entity("degraded_mode");if("on"!==(null==e?void 0:e.state)||"probe"!==e.attributes.reason)return Q;const i=!0===e.attributes.backup_active;return J`<button
      class="pill probe ${i?"orange":"amber"}"
      @click=${this._open("degraded_mode")}
    >
      ${Nt(t,i?"no_probe_backup":"no_probe")}
    </button>`}_renderMode(t){var e,i,o;const n=this._entity("mode");if(!n)return Q;const s=`mode_${n.state}`,a=jt(s)?Nt(t,s):void 0;let r=null!=a?a:n.state;if(!a||function(t,e){return!(!t||!e)&&t.toLowerCase().split("-")[0]===e.toLowerCase().split("-")[0]}(t,Dt(this.hass)))try{r=null!==(o=null===(i=null===(e=this.hass)||void 0===e?void 0:e.formatEntityState)||void 0===i?void 0:i.call(e,n))&&void 0!==o?o:r}catch{}const l="shadow"===n.state||"off"===n.state;return J`<button class="pill mode ${l?"":"teal"}" @click=${this._open("mode")}>
      ${r}
    </button>`}_renderFigures(t,e,i,o,n){var s;const a=this._entity("available_liters"),r=null!==(s=yt(null==a?void 0:a.attributes.shower_temperature))&&void 0!==s?s:40,l=this._value("charge"),c=yt(o.liters_above_comfort),d=null!==c&&i?At(c/i*100,0,100):null,h=null===l?0:At(l,0,100);return J`<button class="liters" @click=${this._open("available_liters")}>
        <span class="figure" style=${n?`color:${n}`:""}
          >${Lt(t,a?yt(a.state):null,0)}<span class="unit"
            >${Nt(t,"liters_unit")}</span
          ></span
        >
        <span class="caption">${Nt(t,"shower_at",{temperature:Lt(t,r,0)})}</span>
      </button>
      <button class="charge" @click=${this._open("charge")}>
        <span class="line"
          ><span>${Nt(t,"charge")}</span><b>${Lt(t,l,0)} %</b></span
        >
        <span class="bar" style="display:block"
          ><i
            style="width:${h}%;background-size:${h>0?1e4/h:100}% 100%"
          ></i
        ></span>
      </button>
      <div class="tiles">
        <button class="tile mean" @click=${this._open("tank_temperature")}>
          <span class="k">${Nt(t,"mean")}</span>
          <span class="v">${Lt(t,e,1)} °C</span>
        </button>
        <button class="tile useful" @click=${this._open("tank_temperature")}>
          <span class="k">${Nt(t,"useful")}</span>
          <span class="v">${Lt(t,d,0)} %</span>
        </button>
      </div>`}_renderDial(t,e,i,o){const n=this._range(),s=this._shownTarget(),a=this._boostActive,r=this._readonly,l=null!==this._pending,c=null==i?void 0:i.attributes.source,d=kt(null==i?void 0:i.attributes.start),h=kt(null==i?void 0:i.attributes.end),u="plan"===c||"anti_legionella"===c,p=Nt(t,l||!a&&!u?"target":a?"target_boost":"target_plan_short");let _,g="";if(null!==this._deadline){const e=Math.max(1,Math.ceil((this._deadline-Date.now())/1e3));_=J`<button class="countdown" @click=${this._cancelCountdown}>
        ${Nt(t,"countdown",{seconds:e})} · ${Nt(t,"cancel")}
      </button>`}else this._dragging?(_=Nt(t,"owner_you"),g="amber"):l?(_=Nt(t,"starting"),g="amber"):null===this._notice||a?this._offerCancel&&a?_=J`<button class="danger cancel-boost" @click=${this._cancelBoost}>
        ${Nt(t,"cancel_boost")}
      </button>`:a||"boost"===c?(_=Nt(t,"owner_boost"),g="amber"):o?(_=Nt(t,"owner_heating"),g="hot"):_=u&&null!==d?null!==h&&h>d?Nt(t,"owner_slot",{start:Rt(d),end:Rt(h)}):Nt(t,"owner_at",{time:Rt(d)}):Nt(t,"owner_idle"):(_=J`<span class="notice"
        >${Nt(t,"boost_skipped",{temperature:Lt(t,this._notice,1)})}</span
      >`,g="amber");const f=null!==s&&Math.abs(s-Math.round(s))<.05,m=null===s?"—":`${Lt(t,s,f?0:1)}°`,w=null===s?"":Nt(t,"dial_value",{temperature:Lt(t,s,f?0:1)});return J`<div
      class="dial ${r?"readonly":"interactive"} ${this._dragging?"dragging":""}"
    >
      <div class="dial-box">
        <div
          class="dial-ring"
          role="slider"
          tabindex=${r?-1:0}
          aria-label=${Nt(t,"dial_label")}
          aria-valuemin=${n.minimum}
          aria-valuemax=${n.maximum}
          aria-valuenow=${null===s?n.minimum:s}
          aria-valuetext=${w}
          aria-readonly=${r?"true":"false"}
          @keydown=${this._keyDown}
          @pointerdown=${this._pointerDown}
          @pointermove=${this._pointerMove}
          @pointerup=${this._pointerUp}
          @pointercancel=${this._pointerCancel}
        >
          <svg viewBox="0 0 ${150} ${140}" aria-hidden="true">
            ${function(t){const{current:e,target:i}=t,o=null===e?Ct:St(t,e),n=null===i?null:St(t,i),s=null===e?bt:wt(e),a=null===i?"#8b93a1":wt(i),r=t.heating?"#ef4444":t.manual?"#f59e0b":a,l=[];if(null!==e&&o>135.5){const t=Math.max(2,Math.ceil(30*(o-Ct)/Et)),i=(o-Ct)/t;for(let n=0;n<t;n++){const s=Ct+n*i,a=Math.min(s+i+.6,o);l.push(K`<path d=${Tt(s,a)} stroke=${wt(10+(n+.5)/t*(Math.max(e,10)-10))}></path>`)}}const[c,d]=Mt(Ct),[h,u]=Mt(o),p=null!==n&&null!==e&&n>o+.5,[_,g]=null===n?[0,0]:Mt(n);return K`
    <defs>
      <filter id="tw-dial-glow" x="-30%" y="-30%" width="160%" height="160%">
        <feGaussianBlur stdDeviation="3.2"></feGaussianBlur>
      </filter>
    </defs>
    <path class="track" d=${Tt(Ct,405)} stroke-width=${9}></path>
    ${p?K`${t.heating?K`<path class="ahead-glow" d=${Tt(o,n)} stroke-width=${12} filter="url(#tw-dial-glow)"></path>`:Q}
          <path class="ahead ${t.heating?"hot":""}" d=${Tt(o,n)} stroke-width=${9}></path>`:Q}
    <g class="filled" fill="none" stroke-width=${9}>${l}</g>
    ${l.length?K`<circle cx=${c} cy=${d} r=${4.5} fill=${bt}></circle>
          <circle cx=${h} cy=${u} r=${4.5} fill=${s}></circle>`:Q}
    ${null!==n?K`<circle class="knob-halo ${t.heating?"hot":""}" cx=${_} cy=${g} r="13" fill=${r}></circle>
          <circle class="knob" cx=${_} cy=${g} r="8.5" stroke=${r}></circle>
          <circle cx=${_} cy=${g} r="3" fill=${r}></circle>`:Q}
  `}({minimum:n.minimum,maximum:n.maximum,current:e,target:s,heating:o&&!l,manual:l||a})}
          </svg>
        </div>
        <div class="dial-centre" role="button" tabindex="0" @keydown=${Yt} @click=${this._centre}>
          <span class="cap ${a&&!l?"boost":""}">${p}</span>
          <span class="big">${m}</span>
          <span class="now">${Nt(t,"now_at",{temperature:Lt(t,e,1)})}</span>
        </div>
        ${r?Q:J`<button
                class="step minus"
                aria-label=${Nt(t,"decrease")}
                @click=${()=>this._nudge(-1)}
              >
                −
              </button>
              <button
                class="step plus"
                aria-label=${Nt(t,"increase")}
                @click=${()=>this._nudge(1)}
              >
                +
              </button>`}
      </div>
      <div class="owner ${g}" aria-live="polite">${_}</div>
    </div>`}_renderAppointment(t){var e;const i=this._entity("plan"),o=Array.isArray(null==i?void 0:i.attributes.blocks)?i.attributes.blocks:[],n=Date.now(),s=o.find(t=>{var e;return(null!==(e=kt(t.start))&&void 0!==e?e:0)>n})||(o.length?o[0]:null);if(!s)return J`<div role="button" tabindex="0" @keydown=${Yt} class="row appointment" @click=${this._open("plan")}>
        <span class="icon">${Jt.clock}</span>
        <span class="text"><span class="first">${Nt(t,"no_appointment")}</span></span>
        <span></span>
      </div>`;const a=kt(s.start),r=yt(s.liters),l={name:s.name,time:null===a?"—":Rt(a),liters:Lt(t,r,0)},c=yt(s.predicted_temperature),d=yt(s.required_temperature),h=null!==c&&null!==d?Nt(t,"appointment_temps",{predicted:Lt(t,c,1),required:Lt(t,d,1)}):null!==c?Nt(t,"appointment_predicted",{predicted:Lt(t,c,1)}):Nt(t,"appointment"),u=null!==(e=xt(this.hass,this._eid("plan_at_risk")))&&void 0!==e?e:!0===s.at_risk;return J`<div role="button" tabindex="0" @keydown=${Yt}
      class="row appointment"
      aria-label=${Nt(t,"appointment")}
      @click=${this._open("plan")}
    >
      <span class="icon ${u?"red":"teal"}">${Jt.clock}</span>
      <span class="text">
        <span class="first"
          >${Nt(t,null===r?"appointment_short":"appointment_line",l)}</span
        >
        <span class="second">${h}</span>
      </span>
      <span class="pill ${u?"red":"teal"}">${Nt(t,u?"at_risk":"covered")}</span>
    </div>`}_renderHeating(t,e){var i,o,n;const s=(null==e?void 0:e.attributes)||{},a=this._entity("actuator"),r=yt(null==a?void 0:a.attributes.power_w),l=null!==r&&r>0?Math.round(r):null,c=s.origin||null,d=kt(s.start),h=kt(s.end),u=`origin_${c}`,p=c&&jt(u)?Nt(t,u):"",_=this._boostActive,g="string"==typeof(null==a?void 0:a.attributes.pending_mode);let f,m=Jt.bolt,w="",b="";if(_){m=Jt.flame,w="amber";const e=(null===(i=this._boostEntity())||void 0===i?void 0:i.attributes)||{},s=null!==(o=this._boostTarget())&&void 0!==o?o:this._value("boost_target"),a=[null===s?Nt(t,"boost_plain"):Nt(t,"boost_until",{temperature:Lt(t,s,s%1?1:0)})],r=kt(e.expected_end),c=null!==r?(r-Date.now())/6e4:yt(e.minutes_left);null!==c&&a.push(Nt(t,"boost_left",{minutes:Math.max(1,Math.ceil(c))})),null!==l&&a.push(`${function(t,e){const i=String(Math.round(Math.abs(e))).replace(/\B(?=(\d{3})+(?!\d))/g,Ot(t)?".":",");return e<0?`-${i}`:i}(t,l)} W`),g&&a.push(Nt(t,"boost_waiting"));const d="compact"===(null===(n=this._config)||void 0===n?void 0:n.size);f=d?a.join(" · "):a[0],b=d?"":a.slice(1).join(" · ")}else if(!0===s.heating){const e=null===d,i="solar"===c&&(e||"manual"!==(null==a?void 0:a.attributes.mode)),o=e||i;m=i?Jt.sun:Jt.bolt,w=i?"yellow":"blue",f=null===l?Nt(t,"heating_now_plain"):Nt(t,"heating_now",{power:l}),b=[o?p:"",e&&null!==h?Nt(t,"until_time",{time:Rt(h)}):""].filter(Boolean).join(" · "),g&&!b&&(b=Nt(t,"boost_waiting"))}else if(null!==d){const e="solar"===c;m=e?Jt.sun:Jt.bolt,w=e?"yellow":"blue";const i=yt(s.energy_kwh),o=[Rt(d)];null!==h&&h>d&&o.push(function(t){const e=Math.max(0,Math.round(t));if(e<60)return`${e} min`;const i=Math.floor(e/60),o=e%60;return o?`${i} h ${o} min`:`${i} h`}((h-d)/6e4)),null!==i&&o.push(`${Lt(t,i,1)} kWh`),f=o.join(" · ");const n=new Date(d).toDateString()===(new Date).toDateString();b=[Nt(t,"next_heating")+(n?"":` (${Nt(t,"tomorrow")})`),p].filter(Boolean).join(" · ")}else f=Nt(t,"nothing_planned"),b=Nt(t,"heating");return J`<div role="button" tabindex="0" @keydown=${Yt}
      class="row heating"
      aria-label=${Nt(t,"heating")}
      @click=${this._open(this._eid("next_heating")?"next_heating":"target_temperature")}
    >
      <span class="icon ${w}">${m}</span>
      <span class="text">
        <span class="first">${f}</span>
        ${b?J`<span class="second">${b}</span>`:Q}
      </span>
      ${this._renderBoostButton(t,_)}
    </div>`}_renderBoostButton(t,e){var i;if(!1===(null===(i=this._config)||void 0===i?void 0:i.show_boost_button)||this._readonly||!this._canBoost)return J`<span></span>`;const o=this._locked;return J`<button
      class="boost-toggle ${e?"on":""} ${o?"waiting":""}"
      aria-pressed=${e?"true":"false"}
      aria-busy=${o?"true":"false"}
      aria-disabled=${o?"true":"false"}
      @click=${this._toggleBoost}
      @keydown=${t=>t.stopPropagation()}
    >
      ${Jt.rocket}<span>${Nt(t,e?"cancel_boost":"boost")}</span>
    </button>`}_renderActuator(t){var e;const i=this._entity("actuator"),o=(null==i?void 0:i.attributes.type)||(null===(e=this._tank)||void 0===e?void 0:e.actuator_type)||"none";if("none"===o)return Q;const n=(null==i?void 0:i.attributes)||{},s=()=>this._moreInfo(n.entity_id||this._eid("actuator"));if("switch"===o){const e="boolean"==typeof n.on?n.on:"on"===(null==i?void 0:i.state)||"off"!==(null==i?void 0:i.state)&&null,o=yt(n.power_w);return J`<div role="button" tabindex="0" @keydown=${Yt}
        class="row actuator switch"
        aria-label=${Nt(t,"actuator")}
        @click=${s}
      >
        <span class="icon ${e?"orange":""}">${Jt.plug}</span>
        <span class="text">
          <span class="first">${Nt(t,"heater_switch")}</span>
          ${null!==o&&e?J`<span class="second">${Math.round(o)} W</span>`:Q}
        </span>
        <span class="pill ${e?"orange":""}"
          >${Nt(t,null===e?"unknown":e?"switch_on":"switch_off")}</span
        >
      </div>`}const a=n.mode||(i?i.state:null),r=yt(n.percent),l=null===r?0:At(r,0,100),c=Nt(t,"manual"===a?"regulator_manual":"automatic"===a?"regulator_automatic":"regulator");return J`<div role="button" tabindex="0" @keydown=${Yt}
      class="row actuator regulator"
      aria-label=${Nt(t,"actuator")}
      @click=${s}
    >
      <span class="icon ${l>0?"orange":""}">${Jt.tune}</span>
      <span class="text">
        <span class="first">${c}</span>
        <span class="bar orange" style="display:block"><i style="width:${l}%"></i></span>
      </span>
      <span class="percent ${l>0?"":"zero"}">${null===r?"—":`${Lt(t,r,0)} %`}</span>
    </div>`}_renderFooter(t){const e=this._entity("cost_today"),i=(null==e?void 0:e.attributes.unit_of_measurement)||"€",o=this._value("water_shortages_7d"),n=null===o?null:Math.round(o);return J`<div class="footer">
      <button class="cost" @click=${this._open("cost_today")}>
        ${Nt(t,"today")}<b>${Lt(t,e?yt(e.state):null,2)} ${i}</b>
      </button>
      <button
        class="shortages ${n?"some":""}"
        @click=${this._open("water_shortages_7d")}
      >
        ${null===n?"":0===n?Nt(t,"no_shortages"):1===n?Nt(t,"shortage_one"):Nt(t,"shortages",{count:n})}
      </button>
    </div>`}}Kt.properties={hass:{attribute:!1},_config:{state:!0},_tank:{state:!0},_failed:{state:!0},_layer:{state:!0},_pending:{state:!0},_dragging:{state:!0},_deadline:{state:!0},_sent:{state:!0},_offerCancel:{state:!0},_tick:{state:!0},_lockedUntil:{state:!0},_notice:{state:!0}},Kt.styles=Wt;const Zt=["show_dial","show_appointment","show_heating","show_boost_button","show_actuator","show_footer"],Qt=["auto","es","en"],Xt={theme:"glass",size:"full",language:"auto",show_dial:!0,show_appointment:!0,show_heating:!0,show_boost_button:!0,show_actuator:!0,show_footer:!0,dial_readonly:!1,animations:!0},te=[["tank_temperature","sensor"],["available_liters","sensor"],["charge","sensor"],["target_temperature","sensor"],["actuator","sensor"],["plan","sensor"],["next_heating","sensor"],["cost_today","sensor"],["water_shortages_7d","sensor"],["plan_at_risk","binary_sensor"],["boost_active","binary_sensor"],["boost_switch","switch"],["mode","select"],["boost_target","number"],["boost_duration","number"],["max_temperature","number"],["boost","button"],["cancel_boost","button"]];class ee extends _t{constructor(){super(...arguments),this._config={},this._asked=!1}setConfig(t){this._config={...t}}willUpdate(){var t;this.hass&&!this._asked&&(this._asked=!0,(t=this.hass,t.callWS({type:"tankwise_heater/entries"})).then(t=>this._entries=t).catch(()=>this._entries=[]))}_emit(t){this._config=t,this.dispatchEvent(new CustomEvent("config-changed",{detail:{config:t},bubbles:!0,composed:!0}))}_set(t,e){const i={...this._config};""===e||null==e||e===Xt[t]?delete i[t]:i[t]=e,this._emit(i)}_setEntity(t,e){const i={...this._config},o={...i.entities||{}};"string"==typeof e&&e.trim()?o[t]=e.trim():delete o[t],Object.keys(o).length?i.entities=o:delete i.entities,this._emit(i)}get _lang(){return Ht(this.hass,this._config.language)}_entrySelector(){const t=this._lang,e=Nt(t,"ed_entry");if(customElements.get("ha-selector"))return J`<ha-selector
        .hass=${this.hass}
        .selector=${{config_entry:{integration:"tankwise_heater"}}}
        .value=${this._config.entry_id}
        .label=${e}
        .required=${!1}
        @value-changed=${t=>{t.stopPropagation(),this._set("entry_id",t.detail.value)}}
      ></ha-selector>`;const i=this._entries||[];return J`<label class="field">
      <span>${e}</span>
      <select
        data-key="entry_id"
        @change=${t=>this._set("entry_id",t.target.value)}
      >
        <option value="" ?selected=${!this._config.entry_id}>
          ${1===i.length?`${i[0].title} ${Nt(t,"ed_only_entry")}`:"—"}
        </option>
        ${i.map(t=>J`<option value=${t.entry_id} ?selected=${t.entry_id===this._config.entry_id}>
              ${t.title}
            </option>`)}
      </select>
    </label>`}_select(t,e,i){var o;const n=this._lang,s=null!==(o=this._config[t])&&void 0!==o?o:Xt[t];return J`<label class="field">
      <span>${Nt(n,e)}</span>
      <select
        data-key=${t}
        @change=${e=>this._set(t,e.target.value)}
      >
        ${i.map(([t,e])=>J`<option value=${t} ?selected=${s===t}>${Nt(n,e)}</option>`)}
      </select>
    </label>`}_check(t){var e;const i=!0===(null!==(e=this._config[t])&&void 0!==e?e:Xt[t]);return J`<label class="check">
      <input
        type="checkbox"
        data-key=${t}
        .checked=${i}
        @change=${e=>this._set(t,e.target.checked)}
      />
      <span>${Nt(this._lang,`ed_${t}`)}</span>
    </label>`}_entityField(t,e){const i=(this._config.entities||{})[t]||"";return customElements.get("ha-selector")?J`<ha-selector
        .hass=${this.hass}
        .selector=${{entity:{domain:e}}}
        .value=${i||void 0}
        .label=${t}
        .required=${!1}
        @value-changed=${e=>{e.stopPropagation(),this._setEntity(t,e.detail.value)}}
      ></ha-selector>`:J`<label class="field">
      <span>${t}</span>
      <input
        type="text"
        data-entity=${t}
        placeholder=${`${e}.…`}
        .value=${i}
        @change=${e=>this._setEntity(t,e.target.value)}
      />
    </label>`}render(){if(!this.hass)return J``;const t=this._lang,e=this._config;return J`<div class="form">
      ${this._entrySelector()}
      <label class="field">
        <span>${Nt(t,"ed_title")}</span>
        <input
          type="text"
          data-key="title"
          .value=${e.title||""}
          @change=${t=>this._set("title",t.target.value.trim())}
        />
      </label>
      ${this._select("theme","ed_theme",[["glass","ed_theme_glass"],["auto","ed_theme_auto"]])}
      ${this._select("size","ed_size",[["full","ed_size_full"],["compact","ed_size_compact"]])}
      ${this._select("language","ed_language",Qt.map(t=>[t,`ed_language_${t}`]))}
      <fieldset>
        <legend>${Nt(t,"ed_sections")}</legend>
        ${Zt.map(t=>this._check(t))}
      </fieldset>
      <fieldset>
        <legend>${Nt(t,"ed_behaviour")}</legend>
        ${this._check("dial_readonly")} ${this._check("animations")}
      </fieldset>
      <details ?open=${Boolean(e.entities&&Object.keys(e.entities).length)}>
        <summary>${Nt(t,"ed_entities")}</summary>
        <p class="hint">${Nt(t,"ed_entities_hint")}</p>
        <div class="entities">
          ${te.map(([t,e])=>this._entityField(t,e))}
        </div>
      </details>
    </div>`}}ee.properties={hass:{attribute:!1},_config:{state:!0},_entries:{state:!0}},ee.styles=h`
    .form {
      display: grid;
      gap: 16px;
      color: var(--primary-text-color);
    }
    .field {
      display: grid;
      gap: 6px;
      font-size: 13px;
    }
    .field > span,
    legend,
    .hint {
      color: var(--secondary-text-color);
      font-size: 12px;
    }
    input[type="text"],
    select {
      font: inherit;
      font-size: 14px;
      color: var(--primary-text-color);
      background: var(--input-fill-color, var(--secondary-background-color, transparent));
      border: 1px solid var(--divider-color, rgba(127, 127, 127, 0.4));
      border-radius: 8px;
      padding: 10px 12px;
      min-height: 42px;
      box-sizing: border-box;
      width: 100%;
    }
    input[type="text"]:focus,
    select:focus {
      outline: 2px solid var(--primary-color);
      outline-offset: -1px;
    }
    fieldset {
      border: 1px solid var(--divider-color, rgba(127, 127, 127, 0.4));
      border-radius: 8px;
      margin: 0;
      padding: 8px 12px 12px;
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(210px, 1fr));
      gap: 6px 12px;
    }
    .check {
      display: grid;
      grid-template-columns: auto 1fr;
      align-items: center;
      gap: 8px;
      font-size: 14px;
      min-height: 32px;
      cursor: pointer;
    }
    .check input {
      width: 18px;
      height: 18px;
      accent-color: var(--primary-color);
    }
    details {
      border: 1px solid var(--divider-color, rgba(127, 127, 127, 0.4));
      border-radius: 8px;
      padding: 10px 12px;
    }
    summary {
      cursor: pointer;
      font-size: 14px;
    }
    .hint {
      margin: 8px 0 12px;
    }
    .entities {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(230px, 1fr));
      gap: 12px;
    }
  `;const ie=[["tankwise-card",Kt],["tankwise-card-editor",ee]];for(const[t,e]of ie)customElements.get(t)||customElements.define(t,e);const oe=window;oe.customCards=oe.customCards||[];const ne={type:"tankwise-card",name:"TankWise",description:(document.documentElement.lang||navigator.language||"").toLowerCase().startsWith("es")?"El termo de un vistazo: agua por capas, litros de ducha, objetivo con boost, citas y calentamiento.":"The water heater at a glance: water by layers, shower litres, target with boost, appointments and heating.",preview:!0,documentationURL:"https://github.com/horizonteroot/ha-tankwise"};oe.customCards.some(t=>t.type===ne.type)||oe.customCards.push(ne);
