'use strict';
let phaseStations=[];
async function runImpact(changed){
  try{
    const res=await api('/api/phases/impact',{changed});
    $('phase-impact').textContent=JSON.stringify(res,null,2);
  }catch(e){fail(e);}
}
async function loadPhaseOverview(){
  try{
    const [catData,stData]=await Promise.all([api('/api/phases/catalogs'),api('/api/phases/stations')]);
    const catalogsEl=$('phase-catalogs');
    catalogsEl.replaceChildren();
    for(const cat of catData.catalogs){
      const card=document.createElement('article');card.className='phase-card';
      card.append(
        node('h4',cat.catalog_id.slice(0,22)+'…'),
        node('p',cat.status+' · semantic_qualification='+cat.semantic_qualification+' · sources='+cat.source_count+' · occurrences='+cat.occurrence_count),
        node('p','Method: '+(cat.derivation?.method||'')),
      );
      catalogsEl.append(card);
    }
    if(catData.invalid?.length){
      const warn=document.createElement('article');warn.className='phase-card';
      warn.append(node('h4','Quarantined invalid catalogs ('+catData.invalid.length+')'),node('p',catData.invalid.map(i=>i.path+': '+i.error).join('\n')));
      catalogsEl.append(warn);
    }
    phaseStations=stData.stations||[];
    const demos=$('phase-demos');demos.replaceChildren();
    for(const station of phaseStations.filter(item=>item.demo_label)){const b=node('button',station.demo_label);b.type='button';b.onclick=()=>loadStationDemo(station.station_id,b);demos.append(b);}
    const stEl=$('phase-stations');stEl.replaceChildren();
    const sel=$('phase-compose-station');
    sel.replaceChildren(node('option','Model-only room'));sel.firstChild.value='';
    for(const st of phaseStations){
      const card=document.createElement('article');card.className='phase-card';
      card.append(node('h4',st.station_id+' · '+st.label),node('p',st.description),node('p','Inputs: '+st.required_inputs.join(', ')+' · Output: '+st.default_output+' · sha256: '+st.sha256.slice(0,16)+'…'));
      stEl.append(card);
      const opt=node('option',st.station_id+' · '+st.label);opt.value=st.station_id;sel.append(opt);
    }
  }catch(e){fail(e);}
}
async function searchPhases(query=''){
  try{
    const res=await api('/api/phases/search',{query,limit:12});
    const el=$('phase-results');el.replaceChildren();
    for(const item of res.items){
      const row=document.createElement('article');row.className='phase-card';
      const label=document.createElement('label');label.className='library-choice';
      const check=document.createElement('input');check.type='checkbox';
      check.dataset.catalogId=item.catalog_id;check.dataset.occurrenceVersion=item.occurrence_version;
      label.append(check,document.createTextNode(item.operation+' · '+item.input_type+' → '+item.output_type+' ['+item.status+']'));
      const meta=node('small','Author: '+item.author+' ('+item.repository+' · '+item.path+':'+item.start_line+'-'+item.end_line+') · src='+item.source_version.slice(0,16)+'… · occ='+item.occurrence_version.slice(0,16)+'…');
      const quote=node('pre',item.quote);
      const impactBtn=node('button','Check impact');impactBtn.type='button';impactBtn.onclick=()=>runImpact([item.source_version]);
      row.append(label,meta,quote,impactBtn);
      el.append(row);
    }
    if(!res.items.length)el.append(node('p','No matching grounded phase occurrences.'));
  }catch(e){fail(e);}
}
$('phases-reload').onclick=async()=>{await loadPhaseOverview();await searchPhases($('phase-query').value);};
$('phase-search-form').onsubmit=async e=>{e.preventDefault();await searchPhases($('phase-query').value);};
async function loadStationDemo(stationId,button){
  if(button)button.disabled=true;
  try{
    const draft=await api('/api/phases/station-demo',{station_id:stationId});
    window.loadDungeonDraft(draft);
    window.switchDungeonView('designer');
  }catch(e){fail(e);}finally{if(button)button.disabled=false;}
}
$('phase-compose-form').onsubmit=async e=>{
  e.preventDefault();
  const b=e.submitter;b.disabled=true;
  try{
    const phaseRefs=Array.from($('phase-results').querySelectorAll('input:checked')).slice(0,2).map(n=>({catalog_id:n.dataset.catalogId,occurrence_version:n.dataset.occurrenceVersion}));
    const stationId=$('phase-compose-station').value;
    const inputRaw=$('phase-compose-input').value||'{}';
    const goal=$('phase-compose-goal').value.trim()||'Execute phase-composed dungeon';
    let starterFiles,rooms;
    if(stationId==='json-filter-sort'){
      starterFiles={'in/task.json':inputRaw};
      rooms=[
        {mode:'station',station_id:'json-filter-sort',mission:'Filter and sort records from in/task.json deterministically offline.',inputs:['in/task.json'],outputs:['out/sorted.json'],depends_on:[],library_ids:[],phase_refs:phaseRefs},
        {mode:'model',mission:'Read out/sorted.json and write only the integer count value to out/count.txt.',inputs:['out/sorted.json'],outputs:['out/count.txt'],depends_on:[1],library_ids:[],phase_refs:[]}
      ];
    }else if(phaseStations.some(item=>item.station_id===stationId&&item.demo_label)){
      await loadStationDemo(stationId,null);
      return;
    }else{
      starterFiles={'in/task.txt':inputRaw};
      rooms=[{mode:'model',mission:goal,inputs:['in/task.txt'],outputs:['out/result.txt'],depends_on:[],library_ids:[],phase_refs:phaseRefs}];
    }
    const draft=await api('/api/phases/compose',{goal,starter_files:starterFiles,rooms});
    window.loadDungeonDraft(draft);
    window.switchDungeonView('designer');
  }catch(e){fail(e);}finally{b.disabled=false;}
};
(async()=>{await loadPhaseOverview();await searchPhases('');})();
