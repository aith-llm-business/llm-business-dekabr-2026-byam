import Lab from './Lab'
import React,{useState,useEffect,useRef} from 'react'
import {createRoot} from 'react-dom/client'
const example={recipient_name:'Соня',personality:'Мечтательная, творческая, заботливая',interests:'Рисование, музыка, прогулки',favorite_colors:'мятный, зелёный',occasion:'День рождения',birth_date:'2003-03-15'}
const labels={name:'Имя монстрика',story:'История',card:'Открытка',reply:'Ответ покупателю'}
const colors={мятный:'#96c8b7',розовый:'#e6adb7',жёлтый:'#efbc51',синий:'#506986',сиреневый:'#bcabda',молочный:'#fff9e7',зелёный:'#779567',коричневый:'#946a52'}
const pretty=m=>m==='local'?'Локально · без API':m
function Yarn(){return <svg viewBox="0 0 54 48" width="50" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><circle cx="21" cy="26" r="16"/><path d="M5 26Q19 27 24 10M7 32Q23 30 29 13M11 38Q28 34 33 17M16 42Q34 36 36 23M8 17l7 6M13 13l6 5M21 7L17 2M29 9l8-7M30 40c8 7 11-7 21-1"/></svg>}
function Spark(){return <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round"><path d="M10 4Q10 13 2 13Q10 13 10 22Q10 13 18 13Q10 13 10 4ZM19 1v7m-3-3.5h6"/></svg>}
async function post(path,payload){
 const res=await fetch('/api/'+path,{method:'POST',headers:{'Content-Type':'application/json','X-Byam':'1'},body:JSON.stringify(payload)})
 const d=await res.json()
 if(!res.ok)throw Error(typeof d.detail==='string'?d.detail:'Проверьте длину и формат полей.')
 return d
}
function App(){
 const [lab,L]=useState(false)
 const [cfg,C]=useState(null),[model,M]=useState('local'),[q,Q]=useState({}),[history,H]=useState([]),[idx,I]=useState(0),[busy,B]=useState(false),[error,E]=useState(''),[editing,T]=useState(false)
 const result=useRef(null)
 useEffect(()=>{fetch('/api/config').then(r=>r.json()).then(c=>{C(c);M(c.default)}).catch(()=>E('Нет связи с мастерской. Обновите страницу.'))},[])
 const current=history[idx],same=current&&JSON.stringify(current.q)===JSON.stringify(q)
 function update(v){Q(v);E('');T(false)}
 const change=(k,v)=>update({...q,[k]:v})
 function field(k,title,hint='',type='text',max=150){return <label>{title}<input type={type} disabled={busy} value={q[k]||''} maxLength={max} placeholder={hint} onChange={e=>change(k,e.target.value)}/></label>}
 async function generate(e){
 e.preventDefault();if(busy)return;B(true);E('');T(false)
 try{const r=await post('run',{q,model})
 if(!r.text){E(r.message+' · '+r.run.seconds.toFixed(2)+' с');return}
 H([{...r,q},...history]);I(0)
 if(innerWidth<850)setTimeout(()=>result.current.scrollIntoView({behavior:'smooth'}),60)
 }catch(e){E(e.message)}finally{B(false)}
 }
 function patch(obj){H(history.map((v,i)=>i===idx?{...v,...obj}:v))}
 function rename(oldName,newName){
 if(!oldName||!newName||oldName===newName)return
 const text={...current.text,name:newName}
 for(const k of ['story','card','reply']) text[k]=text[k].replaceAll(oldName,()=>newName)
 patch({text,approved:false})
 }
 async function approve(){try{const d=await post('approve',{q,model:current.run.model,text:current.text});patch({...d,approved:true});T(false);E('')}catch(e){E(e.message)}}
 const selected=(q.favorite_colors||'').toLowerCase().split(',').map(x=>x.trim()).filter(Boolean)
 const p=current?.plan,b=p?.brief,r=current?.run
 return <><header><nav><div className="brand"><Yarn/>Петелька</div>{cfg?.selector&&<button className="link" disabled={busy} onClick={()=>L(!lab)}>{lab?"Мастерская":"Тестирование"}</button>}{!lab&&cfg?.selector?<label className="model"><span>Модель</span><select aria-label="Модель" disabled={busy} value={model} onChange={e=>{M(e.target.value);E('')}}>{cfg.models.map(m=><option key={m} value={m}>{pretty(m)}</option>)}</select></label>:null}</nav></header>
 {lab?<Lab cfg={cfg} post={post}/>:<main><section><div className="kicker">МАСТЕРСКАЯ ПОДАРКОВ</div><h1>Конструктор<br/>монстриков <i>✳</i></h1>
 <p className="lead">Расскажите о человеке, для которого вяжем друга.</p>
 <form onSubmit={generate}><div className="row"><h2>Анкета получателя</h2><button className="link" type="button" disabled={busy} onClick={()=>update({...example})}>Заполнить пример</button></div>
 <div className="pair">{field('recipient_name','Имя','Например, Соня','text',60)}{field('occasion','Повод','День рождения','text',120)}</div>
 {field('personality','Какой у него характер?','Мечтательный, весёлый, заботливый…','text',500)}
 {field('interests','Чем увлекается?','Рисование, музыка, походы…','text',500)}
 <div className="swatches"><b>Любимые цвета</b>{Object.entries(colors).map(([name,c])=><button type="button" title={name} aria-label={name} aria-pressed={selected.includes(name)} key={name} style={{background:c}} disabled={busy} onClick={()=>change('favorite_colors',(selected.includes(name)?selected.filter(v=>v!==name):[...selected,name]).join(', '))}>{selected.includes(name)?'✓':''}</button>)}</div>
 <input aria-label="Любимые цвета" value={q.favorite_colors||''} placeholder="Выберите выше или впишите свои" disabled={busy} maxLength={150} onChange={e=>change('favorite_colors',e.target.value)}/>
 <details><summary>Пожелания и ограничения</summary>
 <div className="pair">{field('avoid_colors','Исключить цвета','Красный')}{field('eye_color','Цвет глаз','Голубой','text',80)}</div>
 <div className="pair">{field('birth_date','Дата рождения','','date')}{field('zodiac_sign','Знак зодиака','Рыбы','text',20)}</div>
 {field('appearance_wishes','Детали внешности','Шарф, ушки…','text',300)}{field('wishes','Особые пожелания','Например, без браслета','text',500)}
 </details>
 {error&&<p role="alert">{error}</p>}
 <button className="primary" disabled={!cfg||busy}><Spark/>{busy?'Собираем образ…':same?'Создать ещё вариант':'Создать монстрика'}</button>
 <small>{model==='local'?'Локальный шаблон без обращения к модели.':'Один запуск через Disputa расходует лимит команды.'} Только вымышленные данные. Варианты хранятся до обновления страницы.</small>
 </form></section>
 <aside ref={result}>{!current?<figure><div className="tape"/><img src="/static/monster.jpg" alt="Вязаный мятный монстрик в горчичной шапке и шарфе с подарочным набором"/><figcaption><span>Пример подарочного бокса</span><em>♡</em></figcaption></figure>:<article>
 <div className="row tools"><select aria-label="История вариантов" value={idx} disabled={busy} onChange={e=>{I(+e.target.value);T(false);E('')}}>{history.map((v,i)=><option value={i} key={v.run.id}>№ {history.length-i} · {pretty(v.run.model)} · {v.text.name}</option>)}</select><small>{r.seconds.toFixed(2)} с</small></div>
 {!same&&<button className="link tools" onClick={()=>update(current.q)} disabled={busy}>Другая анкета · восстановить её</button>}
 <div className="kicker">ПАСПОРТ МОНСТРИКА · {current.approved?'УТВЕРЖДЁН':'ЧЕРНОВИК'}</div>
 <h2>{current.text.name}</h2><p>{[p.recipient,p.occasion,b['знак']].filter(Boolean).join(' · ')}</p>
 <h3>{b['архетип']}</h3><p>{b['характер']}</p><h3>{b['сила']}</h3><p>{b['действие']}</p>
 <h3>Внешность</h3><p>{[b['детали'],b['глаза']&&'Глаза — '+b['глаза']].filter(Boolean).join('. ')}</p>
 <div className="dots">{p.colors.map(c=><span key={c.name} title={c.name} style={{background:c.hex}}/>)}{p.palette}</div><small>{p.colors.map(c=>c.name).join(' · ')}</small>
 <h3>В коробке</h3><p>Вязаный монстрик · {p.items.map(x=>x.name).join(' · ')}</p>
 {Object.entries(labels).map(([k,title])=>editing?<label key={k}>{title}<textarea rows={k==='name'?1:4} maxLength={k==='name'?40:1100} value={current.text[k]} onFocus={e=>{e.target.dataset.previous=e.target.value}} onBlur={e=>{if(k==='name')rename(e.target.dataset.previous,e.target.value)}} onChange={e=>patch({approved:false,text:{...current.text,[k]:e.target.value}})}/></label>:k!=='name'&&<div key={k}><h3>{title}</h3><p>{k==='card'&&p.recipient?p.recipient+'! ':''}{current.text[k]}</p></div>)}
 {same&&<div className="row tools"><button className="link" onClick={()=>{T(!editing);patch({approved:false})}}>{editing?'К просмотру':'Править тексты'}</button><button className="primary" disabled={busy} onClick={current.approved?()=>window.print():approve}>{current.approved?'Печать / PDF':'Утвердить'}</button></div>}
 {error&&editing&&<p role="alert">{error}</p>}
 <small className="tools">{r.calls?('Токены: '+(r.input??'—')+' вход · '+(r.output??'—')+' выход'):'Шаблон без LLM'} · Учебный каталог</small>
 </article>}
 {!current&&<div className="note"><h2>Что будет в наборе?</h2><p>Образ и суперсила, палитра пряжи, паспорт монстрика и открытка от его лица.</p></div>}</aside>
 </main>}</>
}
createRoot(document.getElementById('root')).render(<App/>)
