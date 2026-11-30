'use strict';
(function(){
  const $=id=>document.getElementById(id);
  const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined&&text!==null)n.textContent=text;if(cls)n.className=cls;return n;};
  let topoData=null;

  async function api(path,data){
    const r=await fetch(path,data?{method:'POST',headers:{'Content-Type':'application/json','X-Dungeon-Request':'1'},body:JSON.stringify(data)}:{});
    const j=await r.json();
    if(!r.ok)throw Error(j.error||'Request failed');
    return j;
  }

  function renderProfileSelect(profiles){
    const sel=$('topo-profile');
    if(!sel)return;
    const prev=sel.value;
    sel.replaceChildren();
    for(const p of profiles){
      const o=el('option',`${p.label} (${p.profile_id})`);
      o.value=p.profile_id;
      sel.append(o);
    }
    if(prev&&profiles.some(p=>p.profile_id===prev))sel.value=prev;
  }

  function renderTopologyView(topo){
    const waves=$('topo-waves');
    if(!waves||!topo)return;
    waves.replaceChildren();
    topo.waves.forEach((wave,idx)=>{
      const card=el('article','');
      card.className='phase-card';
      card.append(el('h4',`Wave ${idx+1} (${wave.length} parallel)`));
      card.append(el('p',wave.join(' + ')));
      waves.append(card);
    });
    const changes=(topo.changes&&topo.changes.length)?('Changes: '+topo.changes.join(' · ')):'Base profile (no overrides)';
    $('topo-summary').textContent=`${topo.label} · ${topo.room_count} rooms · ${topo.wave_count} waves · ${changes}`;
    $('topo-yaml').textContent=topo.yaml||'';
  }

  function renderCatalog(items){
    const box=$('topo-catalog');
    if(!box)return;
    box.replaceChildren();
    for(const room of items){
      const card=el('article','');
      card.className='phase-card';
      const badge=room.station_id?`deterministic station: ${room.station_id}`:'bounded LLM gate';
      card.append(
        el('h4',`${room.room_id} · ${room.title}`),
        el('p',room.purpose),
        el('p',`Mode: ${badge}`,'muted'),
        el('p',`Exit gate: ${room.exit_gate}`,'muted')
      );
      box.append(card);
    }
  }

  function renderRuleCards(rules){
    const box=$('conv-rules-review');
    if(!box)return;
    box.replaceChildren();
    for(const rule of (rules||[])){
      const card=el('article','','phase-card');
      card.append(
        el('h4',`${rule.rule_id} · ${rule.status}`),
        el('p',`${rule.room_id} · ${rule.failure_mode} (seen ${rule.recurrence_count}x)`),
        el('p',rule.rule_summary,'muted')
      );
      if(rule.status==='CANDIDATE_PENDING_REVIEW'){
        const kindSel=document.createElement('select');
        for(const k of ['json_subset','contains_all','not_contains','json_required_keys','non_empty','text_equals']){
          const o=el('option',k);o.value=k;kindSel.append(o);
        }
        const expIn=document.createElement('input');
        expIn.placeholder='{"verdict":"APPROVE"} or tok1, tok2';
        const notesIn=document.createElement('input');
        notesIn.placeholder='Optional review notes';
        const acts=el('div','','draft-actions');
        const appBtn=el('button','Approve as Gate Template');
        appBtn.type='button';
        appBtn.onclick=async()=>{
          try{
            let exp=expIn.value.trim();
            if(kindSel.value==='non_empty')exp=parseInt(exp||'10',10)||10;
            else if(['contains_all','not_contains','json_required_keys'].includes(kindSel.value))exp=exp.split(',').map(s=>s.trim()).filter(Boolean);
            else if(kindSel.value==='json_subset')exp=JSON.parse(exp||'{}');
            await api('/api/conversions/rules/review',{
              rule_id:rule.rule_id,decision:'APPROVED',check_kind:kindSel.value,check_expected:exp,notes:notesIn.value,
            });
            await refreshTopologies();
            if(window.refreshBoardTemplates)await window.refreshBoardTemplates().catch(()=>{});
            $('topo-status').textContent=`Approved ${rule.rule_id} as reusable gate template.`;
          }catch(err){$('topo-status').textContent=err.message;}
        };
        const rejBtn=el('button','Reject');
        rejBtn.type='button';
        rejBtn.onclick=async()=>{
          try{
            await api('/api/conversions/rules/review',{rule_id:rule.rule_id,decision:'REJECTED',notes:notesIn.value});
            await refreshTopologies();
            $('topo-status').textContent=`Rejected ${rule.rule_id}.`;
          }catch(err){$('topo-status').textContent=err.message;}
        };
        acts.append(appBtn,rejBtn);
        card.append(el('label','Template gate kind'),kindSel,el('label','Template expected value'),expIn,el('label','Review notes'),notesIn,acts);
      }else if(rule.check_kind){
        const expTxt=typeof rule.check_expected==='string'?rule.check_expected:JSON.stringify(rule.check_expected);
        card.append(el('p',`Template: ${rule.check_kind} = ${expTxt}`,'muted'));
      }
      box.append(card);
    }
  }

  function renderConversions(data){
    renderRuleCards(data.candidate_rules||[]);
    const pre=$('conv-list');
    if(!pre)return;
    pre.textContent=JSON.stringify({
      total_records:data.total_records,
      pending_rules:data.pending_rules,
      approved_rules:data.approved_rules||0,
      candidate_rules:data.candidate_rules.slice(0,10),
      recent_records:data.records.slice(0,10),
    },null,2);
  }

  async function refreshTopologies(){
    const [topos,convs]=await Promise.all([api('/api/topologies'),api('/api/conversions')]);
    topoData=topos;
    renderProfileSelect(topos.profiles);
    renderCatalog(topos.catalog);
    const active=topos.profiles.find(p=>p.profile_id===$('topo-profile').value)||topos.profiles[0];
    renderTopologyView(active);
    renderConversions(convs);
  }

  window.refreshDungeonTopologies=refreshTopologies;

  const profSel=$('topo-profile');
  if(profSel){
    profSel.onchange=()=>{
      if(!topoData)return;
      const found=topoData.profiles.find(p=>p.profile_id===profSel.value);
      if(found)renderTopologyView(found);
    };
  }

  const reconfForm=$('topo-reconf-form');
  if(reconfForm){
    reconfForm.onsubmit=async e=>{
      e.preventDefault();
      try{
        const unplug=$('topo-unplug').value.split(',').map(s=>s.trim()).filter(Boolean);
        const inject=$('topo-inject').value.split(',').map(s=>s.trim()).filter(Boolean);
        const res=await api('/api/topologies/reconfigure',{
          profile_id:$('topo-profile').value,
          unplug_slots:unplug,
          inject_rooms:inject,
        });
        renderTopologyView(res);
        $('topo-status').textContent='Reconfigured topology validated without cycles.';
      }catch(err){$('topo-status').textContent=err.message;}
    };
  }

  const cleanBtn=$('topo-demo-clean');
  if(cleanBtn){
    cleanBtn.onclick=async()=>{
      try{
        const d=await api('/api/topologies/demo-gates',{poisoned:false});
        window.loadDungeonDraft(d);
        window.switchDungeonView('designer');
      }catch(err){$('topo-status').textContent=err.message;}
    };
  }

  const poisonBtn=$('topo-demo-poisoned');
  if(poisonBtn){
    poisonBtn.onclick=async()=>{
      try{
        const d=await api('/api/topologies/demo-gates',{poisoned:true});
        window.loadDungeonDraft(d);
        window.switchDungeonView('designer');
      }catch(err){$('topo-status').textContent=err.message;}
    };
  }

  const skillForm=$('skill-compile-form');
  if(skillForm){
    skillForm.onsubmit=async e=>{
      e.preventDefault();
      try{
        const itemId=$('skill-item-id').value.trim();
        const markdown=$('skill-markdown').value;
        const payload=itemId?{item_id:itemId}:{skill_name:$('skill-name').value.trim()||'custom-skill',markdown_text:markdown};
        const res=await api('/api/skills/decompose',payload);
        $('skill-compile-out').textContent=JSON.stringify(res.compiled,null,2);
        if(res.draft){
          window.loadDungeonDraft(res.draft);
          $('skill-compile-status').textContent=`Compiled draft ${res.draft.draft_id} (checks: [], installed: false). Review in Dungeon designer.`;
        }
      }catch(err){$('skill-compile-status').textContent=err.message;}
    };
  }

  const convForm=$('conv-form');
  if(convForm){
    convForm.onsubmit=async e=>{
      e.preventDefault();
      try{
        await api('/api/conversions',{
          job_id:$('conv-job-id').value.trim(),
          room_id:$('conv-room-id').value.trim(),
          failure_mode:$('conv-failure').value.trim(),
          root_cause:$('conv-root').value.trim(),
          intervention:$('conv-intervention').value.trim(),
          resulting_state:$('conv-state').value,
          promote_to_permanent_gate:$('conv-promote').checked,
          candidate_gate_rule:$('conv-rule').value.trim(),
        });
        await refreshTopologies();
        $('topo-status').textContent='Conversion record saved to run_telemetry.sqlite.';
      }catch(err){$('topo-status').textContent=err.message;}
    };
  }

  const refreshBtn=$('topo-refresh');
  if(refreshBtn)refreshBtn.onclick=()=>refreshTopologies().catch(err=>{$('topo-status').textContent=err.message;});

  refreshTopologies().catch(()=>{});
})();
