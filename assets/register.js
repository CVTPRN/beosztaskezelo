'use strict';
const container=document.getElementById('periods');
const status=document.getElementById('period-status');
const monthNames=['január','február','március','április','május','június','július','augusztus','szeptember','október','november','december'];
const currentYear=new Date().getFullYear();
let counter=0;
function select(kind,label){
 const el=document.createElement('select');el.setAttribute('aria-label',label);
 el.add(new Option(kind==='year'?'Év':'Hónap',''));
 const items=kind==='year'?Array.from({length:4},(_,i)=>[currentYear+i,currentYear+i]):monthNames.map((m,i)=>[m,i+1]);
 for(const [name,value] of items)el.add(new Option(name,value));
 return el;
}
function validate(){
 let invalid=false;
 for(const row of container.querySelectorAll('fieldset')){
  const [sy,sm,ey,em]=Array.from(row.querySelectorAll('select'),s=>s.value);
  const bad=Boolean(sy&&sm&&ey&&em)&&Number(sy)*12+Number(sm)>Number(ey)*12+Number(em);
  row.classList.toggle('invalid',bad);invalid ||= bad;
 }
 status.textContent=invalid?'A befejező hónap nem lehet korábbi a kezdő hónapnál.':'';
}
function addPeriod(){
 const num=++counter;const row=document.createElement('fieldset');row.className='period';
 const legend=document.createElement('legend');legend.textContent='Időszak '+num;row.append(legend);
 for(const label of ['Kezdő hónap','Befejező hónap']){
  const wrap=document.createElement('div');const title=document.createElement('label');title.textContent=label;
  const pair=document.createElement('div');pair.className='date-pair';
  pair.append(select('year',label+' – év, '+num),select('month',label+' – hónap, '+num));wrap.append(title,pair);row.append(wrap);
 }
 if(num>1){const remove=document.createElement('button');remove.type='button';remove.className='remove';remove.textContent='Időszak eltávolítása';remove.addEventListener('click',()=>{row.remove();validate();});row.append(remove);}
 row.addEventListener('change',validate);container.append(row);
}
document.getElementById('add-period').addEventListener('click',addPeriod);
addPeriod();
