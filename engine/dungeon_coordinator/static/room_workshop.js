'use strict';
(function(){
  const pointer='dungeon-room-workshop-session',editor=()=>window.dungeonBoardEditor;
  const node=(tag,cls,text)=>{const item=document.createElement(tag);if(cls)item.className=cls;if(text!==undefined)item.textContent=String(text);return item;};
  let session=null,preview=null,page=0,busy=false,root=null,lastOpened=null,coachToken=0,workshopGeneration=0,liveUpdate=()=>{};const views=new Map();
  const titles={action:'The job',inputs:'Inputs',outputs:'Deliverables',research_context:'Sources',executor:'Implementation',gates:'Acceptance',test_prompt:'Try it'};
  function sourceLabel(value){
    const declared=session?.questions?.find(question=>question.type==='research_context')?.options?.find(option=>option.value===value)?.label;
    return declared||({officialdocs:'Official documents',primaryresearch:'Primary research',supplieddocuments:'Supplied documents',reputablecoverage:'Reputable coverage',other:'Other sources'})[value]||value;
  }
  async function api(path,data){
    const response=await fetch(path,data?{method:'POST',headers:{'Content-Type':'application/json','X-Dungeon-Request':'1'},body:JSON.stringify(data)}:{});
    let value;try{value=await response.json();}catch(error){throw Error('The workshop response could not be read. Your saved answers remain in the session.');}
    if(!response.ok)throw Error(value.error||'The workshop could not complete this step.');return value;
  }
  function remember(){if(session?.session_id)localStorage.setItem(pointer,session.session_id);}
  function error(message){const line=root?.querySelector('.workshop-error');if(line){line.textContent=message;line.hidden=false;}}
  function button(label,callback,primary=false){
    const item=node('button',primary?'workshop-primary':'',label);item.type='button';item.disabled=busy;
    item.onclick=async()=>{if(busy)return;const generation=workshopGeneration;busy=true;for(const control of root.querySelectorAll('button,input,select,textarea'))control.disabled=true;
      try{await callback();}catch(failure){if(generation===workshopGeneration)error(failure.message);}finally{if(generation!==workshopGeneration)return;busy=false;for(const control of root?.querySelectorAll('button,input,select,textarea')||[])control.disabled=control.hasAttribute('data-workshop-lock')||control.dataset.workshopPending==='1';liveUpdate();}};
    return item;
  }
  function field(parent,label,type='text',value){
    const caption=node('label','workshop-field',label),control=node(type==='textarea'?'textarea':type==='select'?'select':'input');
    if(control.tagName==='INPUT')control.type=type;if(type==='textarea')control.rows=4;control.setAttribute('aria-label',label);
    caption.append(control);parent.append(caption);if(value!==undefined)control.value=value;return control;
  }
  function options(select,values){for(const [value,label] of values){const option=node('option','',label);option.value=value;select.append(option);}}
  function lines(value){return String(value||'').split('\n').map(item=>item.trim()).filter(Boolean);}
  function answerFor(id){return session.answers?.find(answer=>answer.question_id===id)?.value;}
  function currentQuestion(){return session.questions?.[page];}
  function initialPage(){const index=session.questions?.findIndex(question=>question.id===session.next_question?.id);return index>=0?index:Math.max(0,(session.questions?.length||1)-1);}
  function simpleView(q){
    const element=node('div','workshop-answer');
    const labels={action:'Work instructions',inputs:'Named input paths · one per line',test_prompt:'The actual input you will test'};
    let name,description;const classification={};
    if(q.type==='action'){
      name=field(element,'Room name');name.maxLength=120;name.dataset.workshopField='label';name.placeholder='Give this room a useful name';
      description=field(element,'What does this room do?','textarea');description.maxLength=1000;description.rows=2;description.dataset.workshopField='description';description.placeholder='Describe its purpose in your own words.';
      const extra=node('details','workshop-extra');extra.append(node('summary','','Purpose and workflow category'));element.append(extra);
      for(const key of ['purpose','purpose_category','workflow_role']){
        const spec=q.fields?.find(item=>item.id===key),control=field(extra,({purpose:'Purpose',purpose_category:'Purpose category',workflow_role:'Workflow role'})[key],key==='purpose'?'textarea':'select');
        control.dataset.workshopField=key;if(key==='purpose')control.maxLength=1000;else options(control,[['','Choose…'],...(spec?.options||[]).map(value=>[value,value])]);classification[key]=control;
      }
    }
    let parent=element;
    if(q.type==='inputs'){
      const choices=node('div','workshop-choice-chips'),picked=node('p','workshop-hint');element.append(choices,picked);
      const details=node('details','workshop-extra');details.append(node('summary','','Details · explicit artifact paths'));element.append(details);parent=details;
      choices.append(button('Use this room\'s current input slots',()=>{input.value=(q.seed?.paths||[]).join('\n');picked.textContent=`Selected inputs: ${q.seed?.paths?.join(', ')||'none'}`;liveUpdate();}),
        button('Only the text I supply',()=>{input.value='in/task.txt';picked.textContent='Selected input: your supplied task text';liveUpdate();}));
    }
    const input=field(parent,labels[q.type],'textarea');input.maxLength=q.type==='action'?1400:q.type==='test_prompt'?4096:2000;
    input.dataset.workshopField=q.type==='inputs'?'paths':q.type==='action'?'mission':'prompt';
    input.placeholder=q.type==='inputs'?'in/task.txt':q.type==='test_prompt'?'Use a representative real request.':'Describe one bounded action and its deliverable.';
    return {element,fill:value=>{input.value=q.type==='inputs'?(value.paths||[]).join('\n'):value[q.type==='action'?'mission':'prompt']||'';if(name){name.value=value.label||value.name||'';description.value=value.description||'';for(const [key,control] of Object.entries(classification))control.value=value[key]||'';}},
      read:()=>{
        if(q.type==='inputs')return {paths:lines(input.value)};
        const value={[q.type==='action'?'mission':'prompt']:input.value};
        if(name?.value.trim())value.label=name.value.trim();
        if(description?.value.trim())value.description=description.value.trim();
        for(const [key,control] of Object.entries(classification))if(control.value.trim())value[key]=control.value.trim();
        return value;
      }};
  }
  function outputView(q){
    const element=node('div','workshop-answer'),rows=[];
    element.append(node('p','workshop-hint','To test this room, give each deliverable a name, type, required completion state and useful-result criteria. Its independent execution checks stay separate.'));
    const picker=field(element,'Deliverable','select'),panels=node('div');element.append(panels);
    for(const [index,seed] of (q.seed?.outputs||[]).entries()){
      const option=node('option','',seed.name||seed.original_path||seed.path);option.value=index;picker.append(option);
      const panel=node('div','workshop-output');panel.hidden=index!==0;panels.append(panel);
      panel.append(node('p','workshop-hint',`File: ${seed.original_path||seed.path}${seed.path_editable?'':' · existing path retained'}`));
      const controls={},extra=node('details','workshop-extra');extra.append(node('summary','','More delivery details'));
      for(const [key,label,type,advanced] of [
        ['name','What is this deliverable called?','text',false],['kind','Deliverable type','select',false],['format','Output format','text',false],['interaction','Interaction','select',false],
        ['required_state','Required completion state','select',false],['criteria','What makes the result useful?','textarea',false],
        ['description','What will the user receive?','textarea',true],
        ['language','Programming or content language','text',true],['language_version','Language version','text',true],['checker_version','Checker version','text',true],
        ['style','Style requirements','textarea',true],['constraints','Exact requirements · dimensions, schema, limits','textarea',true],
        ['required_libraries','Required libraries · one package and version per line','textarea',true],['opens_with','Opens with','text',true],
        ['interaction_details','Interaction requirements','textarea',true],['lint_profile','Lint profile','text',true]
      ]){
        const control=field(advanced?extra:panel,label,type);control.dataset.key=key;control.dataset.workshopField=`outputs.${index}.${key}`;controls[key]=control;
        if(key==='kind')options(control,[['unspecified','Choose a deliverable type'],['structured_data','Structured data'],['text','Text'],['document','Document'],['filled_form','Filled form'],['test_receipt','Test / audit receipt'],['other','Other artifact']]);
        if(key==='interaction')options(control,[['unspecified','Not decided'],['static','Static'],['interactive','Interactive'],['editable','Editable']]);
        if(key==='required_state')options(control,[['unspecified','Not decided'],['present','Present'],['complete','Complete'],['filled','Filled'],['checks_passed','Checks passed'],['validated','Validated'],['reviewed','Reviewed']]);
        if(key==='format')control.placeholder='For example: JSON, Markdown, HTML';
        if(key==='criteria')control.placeholder='Explain the useful result the recipient must be able to rely on.';
        if(key==='name')control.maxLength=160;if(key==='format')control.maxLength=32;if(key==='criteria')control.maxLength=1500;
        control.oninput=control.onchange=()=>{control.dataset.changed='1';};
      }
      panel.append(extra);rows.push({seed,controls});
    }
    picker.onchange=()=>{Array.from(panels.children).forEach((panel,index)=>{panel.hidden=index!==Number(picker.value);});};
    return {element,fill:value=>{for(const row of rows){const output=value.outputs?.find(item=>(item.original_path||item.path)===(row.seed.original_path||row.seed.path));if(!output)continue;
      for(const [key,control] of Object.entries(row.controls))if(output[key]!==undefined){control.value=key==='required_libraries'?output[key].join('\n'):output[key];control.dataset.changed='1';}}},
      read:()=>({outputs:rows.map(({seed,controls})=>{const result={path:seed.path};if(seed.original_path)result.original_path=seed.original_path;
        for(const [key,control] of Object.entries(controls))if(control.dataset.changed)result[key]=key==='required_libraries'?lines(control.value):control.value;return result;})})};
  }
  function executorView(q){
    const element=node('div','workshop-answer'),select=field(element,'How will this room do the work?','select');
    select.closest('label').hidden=true;
    const choices=[...(q.options||[])];if(!choices.some(choice=>choice.mode==='unsupported'))choices.push({mode:'unsupported',label:'Needs web, tools, tests, document generation or human interaction'});
    options(select,[['','Choose an implementation…']]);
    choices.forEach((choice,index)=>{const option=node('option','',choice.label+(choice.compatible===false?' · needs an adapter':''));option.value=index;option.disabled=choice.compatible===false;select.append(option);});
    const cards=node('div','workshop-executor-cards');element.append(cards);
    const unavailable=node('details','workshop-extra'),otherCards=node('div','workshop-executor-cards');
    const count=choices.filter(choice=>choice.compatible===false).length;unavailable.append(node('summary','',`Other scripts · ${count} need an adapter`),otherCards);
    choices.forEach((choice,index)=>{const choose=button(choice.label,()=>{select.value=String(index);refresh();});choose.dataset.choice=index;choose.setAttribute('aria-pressed','false');if(choice.compatible===false){choose.disabled=true;choose.dataset.workshopLock='1';otherCards.append(choose);}else cards.append(choose);});
    const gap=field(element,'Which implementation piece is missing?','textarea');gap.placeholder='Name the connector, script, test runner or interaction this room needs.';
    gap.dataset.workshopField='implementation_gap';
    const gapLabel=gap.closest('label'),summary=node('p','workshop-hint');element.append(summary);if(count)element.append(unavailable);
    const refresh=()=>{const choice=choices[Number(select.value)];for(const card of cards.children)card.setAttribute('aria-pressed',String(card.dataset.choice===select.value));gapLabel.hidden=!choice||select.value===''||choice.mode!=='unsupported';summary.textContent=select.value===''?'':choice.mode==='model'?'Writes and analyzes supplied text. Web research and external tools need their own implementation piece.':choice.mode==='station'?choice.path_binding==='paired_files'?`Copies 1–${choice.max_pairs} input/output file pairs in their declared order, preserving bytes. Your paths and acceptance checks stay unchanged; no format conversion occurs.`:`Native script inputs: ${(choice.required_inputs||[]).join(', ')||'see its contract'}. The existing paths and guards must remain compatible.`:'Keep this as an implementation gap until the required piece exists.';};
    select.onchange=refresh;refresh();
    return {element,fill:value=>{const index=choices.findIndex(choice=>choice.mode===value.mode&&(value.mode!=='station'||choice.station_id===value.station_id));select.value=index<0?'':String(index);gap.value=value.implementation_gap||'';refresh();},
      prefill:(key,value)=>{const index=choices.findIndex(choice=>choice.compatible!==false&&(key==='mode'&&value!=='station'?choice.mode===value:key==='station_id'?choice.station_id===value:false));if(index<0)return false;select.value=String(index);refresh();return true;},
      read:()=>{if(select.value==='')throw Error('Choose the implementation that matches this room\'s actual work.');const choice=choices[Number(select.value)];
        return choice.mode==='station'?{mode:'station',station_id:choice.station_id,sha256:choice.sha256}:choice.mode==='unsupported'?{mode:'unsupported',implementation_gap:gap.value}:{mode:'model'};}};
  }
  function gatesView(q){
    const element=node('div','workshop-answer'),rows=[];
    element.append(node('p','workshop-hint','Existing independent checks stay fixed. Supply expected results only for outputs that do not yet have a check.'));
    const paths=q.paths||q.seed?.checks?.map(check=>check.path)||[];
    const outputs=new Set([...paths,...(answerFor('outputs')?.outputs||[]).map(item=>item.path),...(session.questions?.find(question=>question.type==='outputs')?.seed?.outputs||[]).map(item=>item.path),...(session.snapshot?.original_room?.outputs||[])]);
    const inputPaths=[...new Set(answerFor('inputs')?.paths??q.input_paths??[])].filter(path=>typeof path==='string'&&/^(in|out)\//.test(path)&&!outputs.has(path));
    for(const path of paths){
      const card=node('section','workshop-gate');card.append(node('h3','',path));element.append(card);
      const kind=field(card,'What independent check should decide acceptance?','select');options(kind,[['','Choose a check…'],['bytes_equal_input','Match a declared input byte for byte'],['text_equals','Exact text'],['numeric_equals','Exact number'],['json_equals','Exact JSON'],['json_subset','Required JSON values'],['json_required_keys','Required JSON fields'],['contains_all','Must include all phrases'],['not_contains','Must exclude phrases'],['regex_match','Text pattern'],['non_empty','Minimum byte count']]);
      const expected=field(card,'Independent expected result','textarea'),sample=field(card,'A valid example for this pattern','textarea');
      const input=field(card,'Declared input to match','select');options(input,[['','Choose an input…'],...inputPaths.map(path=>[path,path])]);
      const relativeHint=node('p','workshop-hint','Compares this output with the actual sealed input bytes on every run. The same check applies to model and script rooms.');card.append(relativeHint);
      const index=rows.length;kind.dataset.workshopField=`checks.${index}.kind`;expected.dataset.workshopField=`checks.${index}.expected`;sample.dataset.workshopField=`checks.${index}.sample`;
      const refresh=()=>{const relative=kind.value==='bytes_equal_input';input.closest('label').hidden=!relative;relativeHint.hidden=!relative;expected.closest('label').hidden=relative;sample.closest('label').hidden=kind.value!=='regex_match';expected.dataset.valueFormat=['json_equals','json_subset'].includes(kind.value)?'json':'text';expected.placeholder=['contains_all','not_contains','json_required_keys'].includes(kind.value)?'One field or phrase per line':kind.value==='json_subset'||kind.value==='json_equals'?'Enter the independent expected JSON':kind.value==='regex_match'?'Enter the pattern':kind.value==='non_empty'?'Enter the minimum byte count':'Enter the independently established expected value';};
      kind.onchange=refresh;refresh();rows.push({path,kind,expected,sample,input,refresh});
    }
    if(!rows.length)element.append(node('p','workshop-hint','Every original output already has a check. Continue with those guards unchanged.'));
    return {element,fill:value=>{for(const row of rows){const check=value.checks?.find(item=>item.path===row.path);if(!check)continue;row.kind.value=check.kind;
      row.expected.value=check.kind==='regex_match'?check.expected?.pattern||'':Array.isArray(check.expected)?check.expected.join('\n'):typeof check.expected==='object'?JSON.stringify(check.expected,null,2):check.expected??'';row.sample.value=check.expected?.sample||'';row.input.value=check.kind==='bytes_equal_input'&&inputPaths.includes(check.expected?.input)?check.expected.input:'';row.refresh();}},
      read:()=>({checks:rows.map(row=>{const kind=row.kind.value;let expected=row.expected.value;if(!kind)throw Error(`Choose an acceptance check for ${row.path}.`);
        if(kind==='bytes_equal_input'){if(!inputPaths.includes(row.input.value))throw Error(`Choose a declared input to match ${row.path}.`);expected={input:row.input.value};}
        if(['contains_all','not_contains','json_required_keys'].includes(kind))expected=lines(expected);
        if(['json_equals','json_subset'].includes(kind)){try{expected=JSON.parse(expected);}catch(error){throw Error(`Enter valid independent expected JSON for ${row.path}.`);}}
        if(kind==='non_empty'){if(!/^\d+$/.test(expected.trim()))throw Error(`Enter a minimum byte count for ${row.path}.`);expected=Number(expected);}
        if(kind==='regex_match')expected={pattern:expected,sample:row.sample.value};return {path:row.path,kind,expected};})})};
  }
  function sourcesView(q){
    const element=node('div','workshop-answer'),choices=node('div','workshop-source-choices'),inputs=[];
    element.append(node('p','workshop-hint','Choose the source mix for this request. A working research connector remains a separate implementation decision.'),choices);
    for(const option of q.options||[]){const label=node('label','workshop-source-choice'),check=node('input');check.type='checkbox';check.value=option.value;check.dataset.workshopField=`source_types.${option.value}`;label.append(check,document.createTextNode(option.label));choices.append(label);inputs.push(check);}
    const exclusions=field(element,'What should we leave out?','textarea');exclusions.dataset.workshopField='exclusions';exclusions.maxLength=1000;exclusions.placeholder='For example: promotional pages, undated material, unsupported claims';
    const more=node('details','workshop-extra');more.append(node('summary','','More source preferences'));element.append(more);
    const timeframe=field(more,'Timeframe · if it matters');timeframe.dataset.workshopField='timeframe';timeframe.maxLength=160;
    const jurisdiction=field(more,'Jurisdiction or geography · if it matters');jurisdiction.dataset.workshopField='jurisdiction';jurisdiction.maxLength=160;
    const fill=value=>{for(const input of inputs)input.checked=(value.source_types||[]).includes(input.value);exclusions.value=value.exclusions||'';timeframe.value=value.timeframe||'';jurisdiction.value=value.jurisdiction||'';};
    return {element,fill,prefill:(key,value)=>{if(key!=='source_types'||!Array.isArray(value)||value.some(type=>!inputs.some(input=>input.value===type)))return false;for(const input of inputs)input.checked=value.includes(input.value);return true;},
      read:()=>({source_types:inputs.filter(input=>input.checked).map(input=>input.value),exclusions:exclusions.value,timeframe:timeframe.value,jurisdiction:jurisdiction.value})};
  }
  function form(q){
    if(views.has(q.id))return views.get(q.id);
    const view=q.type==='outputs'?outputView(q):q.type==='executor'?executorView(q):q.type==='gates'?gatesView(q):q.type==='research_context'?sourcesView(q):simpleView(q);
    const saved=answerFor(q.id);if(saved)view.fill(saved);views.set(q.id,view);return view;
  }
  async function submit(q,view,close=false){
    const generation=workshopGeneration,id=session.session_id;const saved=await api('/api/room-workshop/answer',{session_id:id,question_id:q.id,value:view.read()});if(generation!==workshopGeneration)return;session=saved;remember();views.clear();preview=null;page=initialPage();
    if(close){window.dungeonHUD.closeAll();return;}
    if(!session.next_question){const result=await api('/api/room-workshop/preview',{session_id:session.session_id});if(generation!==workshopGeneration)return;preview=result;render('preview');}else render();
  }
  function findPiece(query){
    remember();window.resetModuleCategory?.();window.switchDungeonView('triage');const search=document.getElementById('modules-search');
    if(search){search.value=String(query||'').slice(0,160);search.dispatchEvent(new Event('input'));search.focus();}
  }
  function prefill(view,suggestion){
    const key=suggestion.field_id;if(view.prefill?.(key,suggestion.value))return true;
    const control=Array.from(view.element.querySelectorAll('[data-workshop-field]')).find(item=>item.dataset.workshopField===key);if(!control)return false;
    if(control.type==='checkbox'){if(typeof suggestion.value!=='boolean')return false;control.checked=suggestion.value;control.dispatchEvent(new Event('change',{bubbles:true}));return true;}
    const value=Array.isArray(suggestion.value)&&control.dataset.valueFormat!=='json'?suggestion.value.join('\n'):suggestion.value&&typeof suggestion.value==='object'?JSON.stringify(suggestion.value,null,2):String(suggestion.value??'');
    if(control.tagName==='SELECT'&&!Array.from(control.options).some(option=>option.value===value&&!option.disabled))return false;
    if(control.maxLength>0&&value.length>control.maxLength)return false;
    control.value=value;control.dispatchEvent(new Event('input',{bubbles:true}));control.dispatchEvent(new Event('change',{bubbles:true}));return true;
  }
  function coach(q,view,parent){
    const box=node('section','workshop-coach'),help=node('button','','Help me think this through');help.type='button';
    let pending=false;
    help.onclick=async()=>{if(pending||busy)return;pending=true;help.dataset.workshopPending='1';help.disabled=true;help.textContent='Thinking…';
      const token=++coachToken,context=session,revision=session.revision,workshop=root;
      const current=()=>token===coachToken&&session===context&&session.revision===revision&&root===workshop&&currentQuestion()?.id===q.id&&views.get(q.id)===view&&box.isConnected;
      try{
      const id=session.session_id,result=await api('/api/room-workshop/coach',{session_id:id});
      if(!current()||result.stale||result.question_id!==q.id)return;
      box.replaceChildren(node('p','workshop-coach-label',result.source==='system1_local'?'Local drafting help':'A starting point'));
      if(result.prompt)box.append(node('p','',result.prompt));if(result.help)box.append(node('p','workshop-hint',result.help));
      const chips=node('div','workshop-choice-chips');for(const suggestion of result.suggestions||[]){
        const exists=view.prefill&&['mode','station_id','source_types'].includes(suggestion.field_id)||Array.from(view.element.querySelectorAll('[data-workshop-field]')).some(item=>item.dataset.workshopField===suggestion.field_id);
        if(exists)chips.append(button(suggestion.label,()=>{if(prefill(view,suggestion))liveUpdate();}));
      }
      box.append(chips,node('p','workshop-hint','Suggestions fill the current answer for you to review. Continue records your decision; nothing is applied automatically.'));
    }catch(failure){if(current())box.replaceChildren(node('p','workshop-hint','Drafting help is unavailable. You can continue with your own answer.'));}
    finally{pending=false;delete help.dataset.workshopPending;help.disabled=busy;help.textContent='Help me think this through';}};
    parent.append(help,box);
  }
  function sourceInterpretation(q,view,parent){
    const original=session.snapshot?.original_room||{};
    if(!session.model_proposal_unverified&&(!Number.isInteger(original.source_line_start)||!Number.isInteger(original.source_line_end)))return;
    const box=node('section','workshop-source-proposal'),start=node('button','','Interpret original source');start.type='button';
    let pending=false;
    const show=proposal=>{
      box.replaceChildren();if(!proposal)return;
      if(!proposal.reviewable||proposal.stale||proposal.binding?.revision!==session.revision){box.append(node('p','workshop-hint',proposal.reason||'This interpretation needs a fresh source review.'));return;}
      box.append(node('h4','','Source interpretation · untested'));
      if(proposal.interpretation?.name)box.append(node('h3','',proposal.interpretation.name));
      if(proposal.interpretation?.description)box.append(node('p','',proposal.interpretation.description));
      for(const card of proposal.cards||[]){
        const section=node('section','workshop-output-review');section.append(node('h4','',card.title),node('p','',card.description),node('p','workshop-hint',[card.purpose_category,card.node_kind,card.execution_kind].join(' · ')),node('p','',`Receives: ${(card.inputs||[]).join(', ')}`));
        for(const output of card.outputs||[])section.append(node('p','',`Produces: ${output.name} · ${output.format} · ${output.path}`));
        const detail=node('details','workshop-extra');detail.append(node('summary','','Action and source references'),node('p','',card.action||''));
        for(const anchor of card.anchors||[])detail.append(node('p','workshop-hint',`Original lines ${anchor.start_line}–${anchor.end_line} · copied reference; interpretation unverified`),node('blockquote','workshop-existing',anchor.quote));
        section.append(detail);box.append(section);
      }
      for(const gap of new Set([...(proposal.interpretation?.unknowns||[]),...(proposal.semantic_generation?.contract_gaps||[])]))box.append(node('p','workshop-hint',gap));
      const annotations=proposal.workshop_annotations?.action;
      if(annotations)box.append(button('Use proposed wording and classification',()=>{
        if(session.model_proposal_unverified!==proposal)throw Error('Interpret the current source again before using this proposal.');
        if(session.revision!==proposal.binding.revision)throw Error('Saved decisions changed. Interpret the current source again.');
        view.fill({...view.read(),...annotations});liveUpdate();
      }));
      else {
        const draft=proposal.interpretation||{};
        if(draft.name)box.append(button('Use proposed name and purpose',()=>{
          if(session.model_proposal_unverified!==proposal||session.revision!==proposal.binding.revision)throw Error('Saved decisions changed. Interpret the current source again.');
          view.fill({...view.read(),label:draft.name,description:draft.description||'',purpose:draft.purpose||'',purpose_category:draft.purpose_category||'',workflow_role:draft.workflow_role||''});liveUpdate();
        }));
        box.append(node('p','workshop-hint','This proposes multiple steps. Their connections and original gates need an explicit mapping before creating rooms. Your work instructions stay as you entered them.'));
      }
      box.append(node('p','workshop-hint','Review the wording, then Continue saves your answer. Inputs, implementations and acceptance checks remain separate decisions.'));
      const details=node('details','workshop-extra');details.append(node('summary','','Source coverage and credits'));
      details.append(node('pre','workshop-existing',JSON.stringify({coverage:proposal.source_coverage,provenance:proposal.provenance},null,2)));box.append(details);
    };
    show(session.model_proposal_unverified);
    start.onclick=async()=>{
      if(pending||busy)return;pending=true;start.disabled=true;start.dataset.workshopPending='1';start.textContent='Reading original source…';
      const id=session.session_id,revision=session.revision,workshop=root;
      try{
        const result=await api('/api/room-workshop/interpret',{session_id:id,revision,goal:view.read().mission||''});
        if(root!==workshop||session?.session_id!==id||session.revision!==revision||currentQuestion()?.id!==q.id||views.get(q.id)!==view||!box.isConnected)return;
        session.model_proposal_unverified=result.model_proposal_unverified;show(result.model_proposal_unverified);
      }catch(failure){if(box.isConnected)box.replaceChildren(node('p','workshop-hint',failure.message));}
      finally{pending=false;delete start.dataset.workshopPending;start.disabled=busy;start.textContent='Interpret original source';}
    };
    parent.append(start,box);
  }
  function inputGuidance(q,parent){
    if(q.type!=='inputs')return;
    const contracts=Object.entries(q.seed?.input_contracts||{});if(!contracts.length)return;
    const box=node('section','workshop-input-guidance');box.append(node('h4','','What this room expects'));
    for(const [path,contract] of contracts){
      const item=node('section','workshop-output-review');item.append(node('h4','',contract.name||path),
        node('p','workshop-hint',`${path} · ${contract.format||'Format needs a decision'}`));
      if(contract.description)item.append(node('p','',contract.description));
      if(contract.constraints||contract.example!==undefined){
        const more=node('details','workshop-extra');more.append(node('summary','','Shape and illustrative input'));
        if(contract.constraints)more.append(node('p','',contract.constraints));
        if(contract.example!==undefined)more.append(node('pre','workshop-existing',JSON.stringify(contract.example,null,2)),
          node('p','workshop-hint','Illustrative input only. It is not loaded automatically and does not set your test expectations.'));
        item.append(more);
      }
      box.append(item);
    }
    parent.append(box);
  }
  function sourceHandoffs(q,view,parent){
    if(!['inputs','outputs'].includes(q.type))return;
    const proposal=session.model_proposal_unverified,binding=proposal?.binding;
    if(!proposal?.reviewable||proposal.stale||session.source_changed||binding?.snapshot_id!==session.snapshot_id)return;
    const rows=proposal.workshop_annotations?.[q.type];if(!rows)return;
    let value,label;
    if(q.type==='inputs'){
      if(!Array.isArray(rows.paths)||!rows.paths.length||rows.paths.some(path=>typeof path!=='string'))return;
      value={paths:[...rows.paths]};label='Use these input paths';
    }else{
      const expected=q.paths||q.seed?.outputs?.map(row=>row.original_path||row.path)||[];
      if(!Array.isArray(rows.outputs)||rows.outputs.some(row=>!row||typeof row!=='object'||typeof row.path!=='string')||JSON.stringify(rows.outputs.map(row=>row.path))!==JSON.stringify(expected))return;
      const fields=['path','name','kind','format','interaction','required_state','description'];
      value={outputs:rows.outputs.map(row=>Object.fromEntries(fields.filter(key=>row[key]!==undefined).map(key=>[key,row[key]])))};
      label='Use these deliverable details';
    }
    const id=session.session_id,snapshot=session.snapshot_id,proposalId=proposal.proposal_id,workshop=root;
    const current=()=>session?.session_id===id&&session.snapshot_id===snapshot&&!session.source_changed&&root===workshop&&currentQuestion()?.id===q.id&&views.get(q.id)===view&&session.model_proposal_unverified===proposal&&proposal.proposal_id===proposalId;
    const box=node('section','workshop-source-proposal');box.append(node('h4','','Earlier source draft · untested'),
      node('p','workshop-hint','This was drafted before your latest answers. Review it against the room you are building; nothing fills automatically.'));
    if(q.type==='inputs')for(const path of value.paths){
      const contract=proposal.interpretation?.required_inputs?.find(row=>row.path===path);
      box.append(node('p','',contract?`${contract.name} · ${contract.format} · ${path}`:path));
      if(contract?.description)box.append(node('p','workshop-hint',contract.description));
    }
    else for(const row of value.outputs)box.append(node('p','',`${row.name||row.path} · ${row.format||'Format undecided'} · ${row.required_state||'Completion undecided'}`));
    box.append(button(label,()=>{if(!current()||!box.isConnected)throw Error('Reopen this question to review the current draft.');view.fill(value);liveUpdate();}),
      node('p','workshop-hint',q.type==='outputs'?'Fills names, types and delivery details. Your useful-result criteria and independent checks stay as you entered them. Continue saves your decision.':'Fills this answer for review. Continue saves your decision; it does not stage files or grant tools.'));
    parent.append(box);
  }
  function answerChip(q,value){
    const text=q.type==='action'?[value.label,value.mission].filter(Boolean).join(' · '):q.type==='inputs'?(value.paths||[]).join(', '):q.type==='outputs'?(value.outputs||[]).map(output=>output.name||output.path).join(', '):q.type==='executor'?value.mode==='station'?value.station_id:value.mode==='model'?'Supplied text':'Implementation gap':q.type==='gates'?`${value.checks?.length||0} missing-output checks`:q.type==='test_prompt'?value.prompt:(value.source_types||[]).map(sourceLabel).join(', ')||'Source preferences';
    return String(text||'Saved decision').slice(0,72);
  }
  function livePreview(aside,mode){
    let values=Object.fromEntries((session.answers||[]).map(answer=>[session.questions.find(question=>question.id===answer.question_id)?.type,answer.value]));
    if(mode==='question'){const q=currentQuestion();try{if(q&&views.has(q.id))values[q.type]=views.get(q.id).read();}catch(error){/* An unfinished typed answer remains undecided. */}}
    aside.replaceChildren(node('h3','',values.action?.label||'Your room, taking shape'),node('p','workshop-hint','Planning preview · untested'));
    if(values.action?.description)aside.append(node('p','',values.action.description));
    if(values.action?.purpose_category||values.action?.workflow_role)aside.append(node('p','workshop-hint',[values.action.purpose_category,values.action.workflow_role].filter(Boolean).join(' · ')));
    for(const [label,text] of [['Job',values.action?.mission||'Describe one useful action'],['Inputs',values.inputs?.paths?.join(', ')||'Choose what you will supply'],['Implementation',values.executor?.mode==='model'?'Analyze supplied text with the local model':values.executor?.mode==='station'?`Native script: ${values.executor.station_id}`:values.executor?.mode==='unsupported'?values.executor.implementation_gap||'Find the implementation piece':'Choose how the work happens']]){
      aside.append(node('h4','',label),node('p','',text));
    }
    aside.append(node('h4','','Deliverables'));
    for(const output of values.outputs?.outputs||[])aside.append(node('p','',`${output.name||output.path} · ${output.format||'Format undecided'} · ${output.interaction||'Interaction undecided'}`));
    if(!values.outputs?.outputs?.length)aside.append(node('p','','Shape the result you want to receive'));
    if(values.research_context){const context=values.research_context;aside.append(node('h4','','Source preferences'),node('p','',(context.source_types||[]).map(sourceLabel).join(', ')||'Source mix undecided'));if(context.timeframe||context.jurisdiction)aside.append(node('p','',[context.timeframe,context.jurisdiction].filter(Boolean).join(' · ')));}
  }
  function questionPanel(main,footer){
    const q=currentQuestion();if(!q){main.append(node('p','','There are no interview questions available. Resume the session or start from the current room.'));return;}
    main.append(node('p','workshop-turn',`Step ${page+1} of ${session.questions.length} · ${titles[q.type]||q.type}`));
    const heading=node('h3','workshop-question',q.text);heading.tabIndex=-1;main.append(heading);inputGuidance(q,main);const view=form(q);main.append(view.element);if(q.type==='action')sourceInterpretation(q,view,main);sourceHandoffs(q,view,main);coach(q,view,main);
    const why=node('details','workshop-extra');why.append(node('summary','','Why this question?'),node('p','',q.explanation||'This decision defines the room contract before it is tested.'));main.append(why);
    const existing=node('details','workshop-extra');existing.append(node('summary','','Existing values · on demand'));
    existing.append(node('p','workshop-hint','Use the current values as a starting point, then revise the answer for this room.'));
    if(q.type==='action')existing.append(node('p','workshop-existing',[q.seed?.label,q.seed?.description,q.seed?.mission||'No work instructions are currently declared.'].filter(Boolean).join('\n\n')));
    if(q.type==='inputs')existing.append(node('p','workshop-existing',(q.seed?.paths||[]).join('\n')||'No explicit input paths.'));
    if(q.type==='outputs')for(const output of q.seed?.outputs||[])existing.append(node('p','workshop-existing',`${output.path} · ${output.name||'Name undecided'} · ${output.format||'Format undecided'} · ${output.interaction||'Interaction undecided'}`));
    if(q.type==='executor')existing.append(node('p','workshop-existing',q.seed?.mode==='station'?`Native script: ${q.seed.station_id}`:q.seed?.mode==='model'?'Current local text model binding.':'Implementation undecided.'));
    if(q.type==='research_context')existing.append(node('p','workshop-existing',[(q.seed?.source_types||[]).map(sourceLabel).join(', '),q.seed?.exclusions,q.seed?.timeframe,q.seed?.jurisdiction].filter(Boolean).join('\n')||'No source preferences recorded.'));
    existing.append(button('Use existing values',()=>{view.fill(q.seed||{});}));main.append(existing);
    const answered=session.answers?.some(answer=>answer.question_id===q.id);
    if(answered)main.append(node('p','workshop-hint','Saving a revised answer refreshes the dependent decisions and test plan. Earlier records remain in the session history.'));
    if(page>0)footer.append(button('Back',()=>{page--;render();}));
    footer.append(button('Save and resume later',()=>submit(q,view,true)),button(answered?'Save revision and continue':'Continue',()=>submit(q,view),true));
  }
  function previewPanel(main,footer){
    const candidate=preview?.candidate||{},gaps=[...(preview?.implementation_gaps||[]),...(preview?.blockers||[])];
    main.append(node('h3','workshop-question','Preview this room'),node('p','workshop-hint','Candidate only · untested. The source and its original guards are preserved.'));
    if(candidate.label)main.append(node('h3','workshop-candidate-name',candidate.label));
    if(candidate.description)main.append(node('p','workshop-candidate-description',candidate.description));
    const plan=node('section','workshop-preview');plan.append(node('h4','','The job'),node('p','',candidate.mission||candidate.instructions||'Work instructions still need a decision.'),node('h4','','Inputs'),node('p','',(candidate.inputs||[]).join(', ')||'No explicit inputs'));
    plan.append(node('h4','','Deliverables'));
    for(const path of candidate.outputs||[]){
      const output=candidate.output_contracts?.[path]||{},card=node('div','workshop-output-review');
      card.append(node('p','',`${output.name||path} · ${output.format||'Format undecided'} · ${output.interaction||'Interaction undecided'}`));
      if(output.description)card.append(node('p','workshop-hint',output.description));
      if(output.criteria)card.append(node('p','workshop-hint',`Useful result: ${output.criteria}`));
      const details=node('details','workshop-extra');details.append(node('summary','','Delivery details'),node('p','',`File: ${path}`));
      for(const [key,label] of [['language','Language'],['language_version','Language version'],['checker_version','Checker version'],['style','Style'],['constraints','Exact requirements'],['opens_with','Opens with'],['interaction_details','Interaction requirements']])if(output[key])details.append(node('p','',`${label}: ${output[key]}`));
      if(output.required_libraries?.length)details.append(node('p','',`Required libraries: ${output.required_libraries.join(', ')}`));card.append(details);plan.append(card);
    }
    if(candidate.research_context){const context=candidate.research_context;plan.append(node('h4','','Source preferences'),node('p','',(context.source_types||[]).map(sourceLabel).join(', ')||'Source mix undecided'));if(context.exclusions)plan.append(node('p','',`Leave out: ${context.exclusions}`));if(context.timeframe||context.jurisdiction)plan.append(node('p','',[context.timeframe,context.jurisdiction].filter(Boolean).join(' · ')));}
    plan.append(node('h4','','Acceptance'),node('p','',`${candidate.checks?.length||0} configured checks. Existing independent guards are retained; the candidate has not passed a task test.`));
    const mode=candidate.station_id?`Native script · ${candidate.station_id}`:candidate.implementation_state==='UNBOUND'?'Implementation piece needed':'Local model · supplied text to text files';plan.append(node('h4','','Implementation'),node('p','',mode));main.append(plan);
    if(preview?.changes?.length){const changes=node('details','workshop-extra');changes.append(node('summary','',`${preview.changes.length} proposed field changes`));for(const change of preview.changes)changes.append(node('p','',String(change.field).replaceAll('_',' ')));main.append(changes);}
    if(gaps.length){main.append(node('h4','','Choose the next piece'));for(const gap of [...new Set(gaps)]){const row=node('div','workshop-gap');row.append(node('p','',gap),button('Find a piece',()=>findPiece(gap)));main.append(row);}}
    footer.append(button('Back to decisions',()=>{page=initialPage();render();}),button('Save and resume later',()=>{remember();window.dungeonHUD.closeAll();}));
    const create=button('Create candidate room',async()=>{
      const generation=workshopGeneration,id=session.session_id,result=await api('/api/room-workshop/apply',{session_id:id});if(generation!==workshopGeneration)return;await editor().replace(result.board,result.room_id);if(generation!==workshopGeneration)return;
      const updated=await api('/api/doctors/'+encodeURIComponent(id));if(generation!==workshopGeneration)return;session=updated;session.applied=session.applied||{board_id:result.board.dungeon_id,room_id:result.room_id};
      session.applied_test_prompt=result.test_prompt||preview?.test_prompt||'';session.applied_gaps=result.implementation_gaps||[];session.applied_ready=result.ready_for_test??preview?.ready_for_test??false;remember();render('applied');
    },true);
    if(!preview?.can_apply){create.disabled=true;create.dataset.workshopLock='1';}footer.append(create);
  }
  function plannedTestFiles(main,applied){
    const slots=preview?.test_input_slots||[],files=Object.values(session.module_build_context?.evidence_files||{}),controls=[];
    if(!slots.length||!session.module_build_context)return ()=>({});
    const prior=session.test_input_selection,map=editor().getMap(),ids=new Set(files.map(file=>file.artifact_id));
    const current=prior?.workshop_revision===session.revision&&applied.session_revision===session.revision&&prior.board_id===applied.board_id&&prior.board_revision_id===applied.revision_id&&map?.dungeon_id===applied.board_id&&map?.revision_id===applied.revision_id;
    const saved=current&&Object.entries(prior.evidence_bindings||{}).every(([path,id])=>slots.includes(path)&&ids.has(id))?prior.evidence_bindings:{};
    const details=node('details','workshop-extra');details.append(node('summary','','Test files from this plan'),node('p','workshop-hint','Choose retained source files for this test. Room Tester will load them for review; you still choose Run real room test.'));
    for(const path of slots){
      const select=field(details,path,'select');options(select,[['','Attach in Room Tester'],...files.map(file=>[file.artifact_id,`${file.name} · ${file.sha256.slice(0,12)}`])]);
      select.value=saved?.[path]||'';controls.push({path,select});
    }
    if(!files.length)details.append(node('p','workshop-hint','No plan evidence files are available. Attach the test files in Room Tester.'));
    main.append(details);
    return ()=>Object.fromEntries(controls.filter(({select})=>select.value).map(({path,select})=>[path,select.value]));
  }
  async function openAppliedTester(applied,bindings){
    const generation=workshopGeneration,shown=root,record=session,revision=record.revision;
    const evidenceBindings={...bindings},prompt=record.applied_test_prompt||preview?.test_prompt||applied.test_prompt||'';
    if(!Object.keys(evidenceBindings).length){window.openDungeonRoomTester(applied.room_id,{prompt});return;}
    const current=()=>generation===workshopGeneration&&root===shown&&shown.isConnected&&session===record&&record.revision===revision;
    await editor().persist();if(!current())return;
    const map=editor().getMap();
    if(map?.dungeon_id!==applied.board_id||map?.revision_id!==applied.revision_id)throw Error('The candidate changed. Open its exact applied version before selecting test files.');
    const prepared=await api('/api/room-workshop/prepare-test',{session_id:record.session_id,revision,evidence_bindings:evidenceBindings});if(!current())return;
    const observed=editor().getMap();
    if(prepared.queued!==false||prepared.board_id!==applied.board_id||prepared.board_revision_id!==applied.revision_id||observed?.dungeon_id!==applied.board_id||observed?.revision_id!==applied.revision_id)throw Error('The test inputs or candidate version changed. Review them before opening Room Tester.');
    window.openDungeonRoomTester(applied.room_id,{reuse_request_id:prepared.request_id,prompt});
  }
  function appliedPanel(main,footer){
    const applied=session.applied,gaps=session.applied_gaps||preview?.implementation_gaps||[],ready=session.applied_ready??preview?.ready_for_test??false;
    main.append(node('h3','workshop-question','Your candidate room is on a new map'),node('p','workshop-hint','Candidate fork · the graph and other rooms are retained. Room Tester shows current version reports and tests the actual input against the unchanged checks.'));
    if(gaps.length){for(const gap of gaps){const row=node('div','workshop-gap');row.append(node('p','',gap),button('Find a piece',()=>findPiece(gap)));main.append(row);}}
    else main.append(node('p','',ready?'Next: try the real task in Room Tester, inspect the actual output, then refine this room if needed.':'Continue the remaining room decisions before testing this candidate.'));
    footer.append(button('Refine this candidate',()=>begin(applied.room_id)));
    if(ready){const bindings=plannedTestFiles(main,applied);footer.append(button('Run Room Tester',()=>openAppliedTester(applied,bindings()),true));}
    const rooms=editor().getMap()?.rooms||[],index=rooms.findIndex(room=>room.id===applied.room_id),next=index>=0?rooms[index+1]:null;
    if(next)footer.append(button('Next room',()=>window.openDungeonRoomWorkshop(next.id)));
    footer.append(button('Save and close',()=>{remember();window.dungeonHUD.closeAll();}));
  }
  function render(mode='question'){
    root=node('div','room-workshop');const header=node('header','workshop-intro');
    const room=session.snapshot?.original_room||{},name=session.answers?.find(answer=>answer.question_id==='action')?.value?.label||room.label||editor().getMap()?.rooms.find(item=>item.id===session.room_id)?.label||'One room at a time';
    header.append(node('p','workshop-eyebrow','ROOM WORKSHOP'),node('h2','',name),node('p','','Decide the job, preview a candidate, then try the real task.'));
    const progress=node('progress');progress.max=session.questions?.length||1;progress.value=session.answers?.length||0;progress.setAttribute('aria-label','Saved room decisions');header.append(progress);root.append(header);
    const layout=node('div','workshop-layout');
    const main=node('div','workshop-main'),footer=node('footer','workshop-actions'),message=node('p','workshop-error');main.setAttribute('role','region');main.setAttribute('aria-label','Room building question');message.hidden=true;message.setAttribute('role','alert');main.append(message);
    const transcript=node('div','workshop-transcript');transcript.setAttribute('aria-label','Saved answers · select one to revise');
    for(const answer of session.answers||[]){const index=session.questions.findIndex(question=>question.id===answer.question_id),q=session.questions[index];if(!q)continue;
      const inherited=String(answer.source||'').startsWith('inherited');const chip=button(`${titles[q.type]||q.type}: ${answerChip(q,answer.value)}${inherited?' · inherited':''}`,()=>{page=index;render();});chip.setAttribute('aria-label',`Revise ${titles[q.type]||q.type}: ${answerChip(q,answer.value)}`);transcript.append(chip);}
    if(transcript.children.length)main.append(transcript);
    if(session.source_changed){main.append(node('h3','workshop-question','Start from the current room'),node('p','','The source changed since this interview. Your previous answers remain saved.'));footer.append(button('Start a fresh workshop',()=>begin(session.room_id),true));}
    else if(mode==='preview')previewPanel(main,footer);else if(mode==='applied'&&session.applied)appliedPanel(main,footer);else questionPanel(main,footer);
    layout.append(main);
    if(mode==='question'){
      const live=node('details','workshop-live'),liveBody=node('div','workshop-live-body');live.open=window.innerWidth>720;live.append(node('summary','','Room preview'),liveBody);
      liveUpdate=()=>livePreview(liveBody,mode);main.addEventListener('input',()=>liveUpdate());main.addEventListener('change',()=>liveUpdate());layout.append(live);
    }else{layout.classList.add('workshop-layout-review');liveUpdate=()=>{};}
    root.append(layout,footer);window.dungeonHUD.showPopup('Room workshop',root);liveUpdate();main.querySelector('.workshop-question')?.focus({preventScroll:true});
  }
  async function begin(roomId,generation=++workshopGeneration){busy=false;const next=await api('/api/room-workshop/start',{room_id:roomId});if(generation!==workshopGeneration)return;session=next;views.clear();preview=null;page=initialPage();remember();render();}
  window.openDungeonRoomWorkshopRecord=function(prior){
    workshopGeneration++;coachToken++;busy=false;
    if(prior.mode!=='room_build')throw Error('Select a room-workshop session.');
    session=prior;views.clear();preview=null;page=initialPage();remember();render();
  };
  window.openDungeonRoomWorkshop=async function(roomId){
    const generation=++workshopGeneration;busy=false;
    const selected=roomId||lastOpened||editor().selected()?.id;if(!selected){editor().status('Select a room to build.');return;}
    try{
      const saved=localStorage.getItem(pointer);let prior=saved?await api('/api/doctors/'+encodeURIComponent(saved)).catch(()=>null):null;if(generation!==workshopGeneration)return;
      const boardId=editor().getMap()?.dungeon_id;
      if(prior?.mode==='room_build'&&prior.room_id===selected&&(prior.board_id===boardId||prior.applied?.board_id===boardId)){session=prior;views.clear();page=initialPage();preview=null;
        if(session.applied?.board_id===editor().getMap()?.dungeon_id){const result=await api('/api/room-workshop/preview',{session_id:session.session_id});if(generation!==workshopGeneration)return;preview=result;render('applied');return;}
        if(!session.next_question){const result=await api('/api/room-workshop/preview',{session_id:session.session_id});if(generation!==workshopGeneration)return;preview=result;render('preview');}else render();
      }else await begin(selected,generation);
    }catch(failure){if(generation!==workshopGeneration)return;const body=node('div','room-workshop workshop-load-error');body.append(node('h3','','Room workshop could not open'),node('p','',failure.message));window.dungeonHUD.showPopup('Room workshop',body);}
  };
  document.addEventListener('dungeon-popup-changed',event=>{if(event.detail?.content!==root){workshopGeneration++;coachToken++;busy=false;}});
  const openRoom=window.openDungeonRoom;if(openRoom)window.openDungeonRoom=function(roomId){lastOpened=roomId;return openRoom.call(this,roomId);};
  const more=document.querySelector('.hud-room-more');if(more){const entry=node('button','','Build / refine room…');entry.type='button';entry.onclick=()=>window.openDungeonRoomWorkshop(lastOpened||editor().selected()?.id);more.append(entry);}
  document.addEventListener('dungeon-room-workshop-requested',event=>window.openDungeonRoomWorkshop(event.detail?.room_id));
  document.addEventListener('dungeon-run-updated',event=>{
    const {request,job}=event.detail||{},applied=session?.applied;
    if(!applied||request?.board_id!==applied.board_id||!['CLEARED','ANDON','FAILED','CANCELLED'].includes(job?.status)||!Object.values(request.board_room_map||{}).includes(applied.room_id))return;
    const tester=document.querySelector('.room-tester-workbench');if(!tester||tester.querySelector('.workshop-return'))return;
    const next=node('div','workshop-return');next.append(node('p','','Use the observed result to refine this candidate or continue building the next room.'),button('Refine this candidate',()=>begin(applied.room_id)),button('Back to workshop',()=>window.openDungeonRoomWorkshop(applied.room_id)));tester.append(next);
  });
})();
