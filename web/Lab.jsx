import React,{useEffect,useState} from 'react'
const statuses={draft:'Черновик',error:'Ошибка',clarify:'Уточнение'}
export default function Lab({cfg,post}){
 const [models,setModels]=useState(['local']),[info,setInfo]=useState({jobs:[],cases:20}),[id,select]=useState(''),[rows,setRows]=useState([]),[error,fail]=useState(''),[waiting,setWaiting]=useState(false),[tick,refresh]=useState(0)
 const job=info.jobs.find(j=>j.id===id),active=info.jobs.find(j=>['Запуск','Остановка'].includes(j.state))
 useEffect(()=>{
 let alive=true,timer
 async function poll(){
 try{
 const res=await fetch('/api/lab')
 if(!res.ok)throw Error()
 const state=await res.json()
 if(!alive)return
 setInfo(state)
 if(!id&&state.jobs.length)select(state.jobs[0].id)
 if(id){
 const data=await (await fetch('/api/lab/'+id)).json()
 if(alive&&Array.isArray(data))setRows(data)
 }
 }catch{if(alive)fail('Не удалось обновить журнал. Проверьте соединение.')}
 finally{if(alive)timer=setTimeout(poll,2500)}
 }
 poll();return()=>{alive=false;clearTimeout(timer)}
 },[id,tick])
 async function send(path,payload={}){
 setWaiting(true);fail('')
 try{
 const data=await post('lab'+path,payload)
 if(!path){select(data.id);setRows([])}
 refresh(v=>v+1)
 }catch(e){fail(e.message)}finally{setWaiting(false)}
 }
 const paid=models.filter(m=>m!=='local').length*info.cases
 function start(){
 if(paid&&!window.confirm('До '+paid+' платных вызовов Disputa. Они расходуют общий лимит команды. Запустить?'))return
 send('',{models,paid:paid>0})
 }
 return <div className="lab"><div className="kicker">ЧЕКПОИНТ 3 · ЭКОНОМИКА</div><h1>Тестирование</h1>
 <p>Один сценарий, {info.cases} вымышленных анкет на модель. Можно выбрать до пяти моделей. Свободно {info.remaining??'…'} вызовов по лимиту приложения за 24 часа.</p>
 <article><div className="choices">{cfg.models.map(m=><label key={m}><input type="checkbox" checked={models.includes(m)} disabled={waiting||models.length>=5&&!models.includes(m)} onChange={()=>setModels(models.includes(m)?models.filter(x=>x!==m):[...models,m])}/>{m==='local'?'Локально · без API':m}</label>)}</div>
 <div className="row"><button className="primary" disabled={!models.length||waiting||!!active||paid>info.remaining} onClick={start}>Запустить · {models.length*info.cases} анкет</button>
 <small>{paid>info.remaining?'Недостаточно доступных вызовов':paid?'До '+paid+' платных вызовов':'Без расходов'}</small>
 {active&&<button className="link" disabled={waiting||active.state==='Остановка'} onClick={()=>{if(confirm('Остановить серию '+active.id+' после текущей анкеты?'))send('/'+active.id+'/stop')}}>Остановить серию</button>}</div></article>
 {error&&<p role="alert">{error}</p>}
 <div className="row"><h2>Журнал серий</h2>{info.jobs.length>0&&<select aria-label="Серия" value={id} onChange={e=>{select(e.target.value);setRows([])}}>{info.jobs.map(j=><option key={j.id} value={j.id}>{j.id} · {j.state}</option>)}</select>}</div>
 {!job?<p>После запуска здесь появятся результаты.</p>:<>
 <p>{job.models.join(' · ')} · {rows.length} из {job.total} · решено {rows.filter(r=>r.solved).length} · проверено вручную {rows.filter(r=>r.review!=null).length}</p>
 <progress max={job.total} value={rows.length}/>
 {!!rows.length&&<div className="downloads">{['runs.json','runs.csv','summary.csv'].map((k,i)=><a key={k} href={'/api/lab/'+id+'/file/'+k} download>{['Журнал JSON','Журнал CSV','Сводка CSV'][i]} ↓</a>)}</div>}
 <small>Откройте строку для проверки ответа. Оценки общие для всей команды. Пустая стоимость означает, что API не прислал цену.</small>
 {rows.map(d=><details key={d.id}><summary><strong>{d.case} · {d.model}</strong> {statuses[d.status]} · {d.seconds.toFixed(2)} с · {d.solved?'Решено':'Не решено'}{d.review!=null?' ✓':''}</summary>
 <p>Вход {d.input??'—'} · Выход {d.output??'—'} · Вызовов {d.calls} · Стоимость {d.cost??'—'} {d.attempts[0]?.currency}</p>
 <p>{Object.values(d.sample?.questionnaire||{}).flat().join(' · ')}</p>
 {d.sample?.message&&<p>{d.sample.message}</p>}
 {d.sample?.text&&<><h2>{d.sample.text.name}</h2><p>{d.sample.plan.palette} · {d.sample.plan.items.map(i=>i.name).join(' · ')}</p><p>{Object.values(d.sample.plan.brief).join(' · ')}</p>{['story','card','reply'].map(k=><p key={k}>{d.sample.text[k]}</p>)}</>}
 <select aria-label={'Оценка '+d.case} disabled={waiting} value={String(d.review)} onChange={e=>send('/'+id+'/review/'+d.id,{solved:JSON.parse(e.target.value)})}><option value="null">Авто · {d.automatic?'решено':'не решено'}</option>{d.status!=='error'&&<option value="true">Решено</option>}<option value="false">Не решено</option></select>
 </details>)}</>}</div>
}
