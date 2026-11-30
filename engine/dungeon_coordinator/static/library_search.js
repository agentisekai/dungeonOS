'use strict';
(function(){
  const normalize=value=>String(value||'').normalize('NFKD').replace(/[\u0300-\u036f]/g,'').toLocaleLowerCase().replace(/[^\p{L}\p{N}]+/gu,' ').trim();
  const collator=new Intl.Collator(undefined,{numeric:true,sensitivity:'base',ignorePunctuation:true});
  const purposeColors={'Unclassified':'#8193a5','Intake & Clarification':'#54c9da','Research & Retrieval':'#7da8ff','Planning':'#b59aff','Build':'#57d6a0','Transform':'#6dbbe8','Validation & Testing':'#e8cc64','Review & Audit':'#e8a870','Security & Scope':'#f1849a','Delivery & Packaging':'#65d1c9','Diagnosis & Repair':'#da95d9','Routing & Orchestration':'#a5c579','Learning & Retrospective':'#a3afce'};
  window.dungeonLibrarySearch={
    outputTerms:artifacts=>(artifacts||[]).map(a=>[a.path,a.name,a.kind,a.format,a.interaction,a.interaction_details,a.opens_with,a.constraints,a.language,a.language_version,a.checker_version,a.style,(a.required_libraries||[]).join(' '),a.required_state,a.description,a.criteria,(a.required_fields||[]).join(' '),a.acceptance].join(' ').replaceAll('_',' ')).join(' '),
    outputSummary:a=>`${a.name||a.path} · ${a.format||'Format unspecified'}${a.format_basis==='filename'?' (filename only)':''} · ${a.interaction&&a.interaction!=='unspecified'?a.interaction:'Interaction unspecified'}`,
    purposeColors,purposeColor:name=>purposeColors[name]||purposeColors.Unclassified,
    matches(value,query){const text=normalize(value);return normalize(query).split(/\s+/).every(word=>text.includes(word));},
    compare:(a,b)=>collator.compare(a,b)
  };
})();
