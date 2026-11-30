'use strict';
(function(){
  const editor=()=>window.dungeonBoardEditor;
  const node=(tag,cls,text)=>{const item=document.createElement(tag);if(cls)item.className=cls;if(text!==undefined)item.textContent=String(text);return item;};
  let current=null,qualificationStatus=null,statusRequest=0;
  const matches=(status,board)=>Boolean(status?.board_id&&status?.board_revision_id&&status.board_id===board?.dungeon_id&&status.board_revision_id===board?.revision_id);
  const normalStatus=board=>matches(qualificationStatus,board)?qualificationStatus:board?.normal_use_readiness;
  const badge=node('button','hud-readiness','Readiness unknown');badge.type='button';badge.id='board-readiness';
  function mount(){const title=document.getElementById('hud-map-title');if(title&&!badge.isConnected)title.after(badge);}
  function render(map){
    current=map;mount();const readiness=map?.run_readiness;
    const state=['NEEDS_CONFIGURATION','READY_FOR_INPUTS'].includes(readiness?.state)?readiness.state:'UNKNOWN';
    const normal=normalStatus(map),rooms=normal?.rooms||[],passed=rooms.filter(row=>row.state==='SMOKE_PASSED'&&row.report?.report_id&&row.report.version_id===row.version_id).length;
    const ready=normal?.state==='SMOKE_READY'&&rooms.length>0&&passed===rooms.length;
    badge.dataset.state=state==='READY_FOR_INPUTS'?ready?'SMOKE_READY':normal?.state==='SMOKE_REQUIRED'?'SMOKE_REQUIRED':'UNKNOWN':state;
    badge.textContent=state==='NEEDS_CONFIGURATION'?`Needs setup · ${readiness.issues?.length||readiness.rooms_with_issues||0}`:state==='READY_FOR_INPUTS'?ready?'Smoke-tested':normal?.state==='SMOKE_REQUIRED'?`Needs smoke test · ${rooms.length-passed}`:'Test status unknown':'Readiness unknown';
    badge.setAttribute('aria-label',badge.textContent+' · open setup and smoke-test summary');
    badge.title=ready?'Current room versions have report-backed smoke tests. Actual task behavior remains limited to the recorded evidence.':'Inspect setup and current-version test reports before normal use. Test remains available.';
  }
  function action(label,callback,errors){
    const item=node('button','',label);item.type='button';item.onclick=async()=>{item.disabled=true;try{await callback();}catch(error){errors.textContent=error.message;errors.hidden=false;}finally{item.disabled=false;}};return item;
  }
  window.refreshDungeonRoomReports=async function(){
    const token=++statusRequest,response=await fetch('/api/room-reports/status');
    const status=await response.json();if(!response.ok)throw Error(status.error||'Smoke-test status could not be read.');
    const board=editor()?.getMap()||current;if(!matches(status,board))throw Error('The active board or revision changed during report lookup.');
    if(token===statusRequest){qualificationStatus=status;render(board);}return status;
  };
  function smokeStatus(body,board,errors){
    const normal=normalStatus(board),rooms=normal?.rooms||[],section=node('section','readiness-smoke');section.append(node('h3','','Room smoke tests'));
    if(!normal||!['SMOKE_READY','SMOKE_REQUIRED'].includes(normal.state)){
      section.append(node('p','readiness-note','Current-version report status has not been returned. No room is claimed tested here.'));
    }else{
      const passed=rooms.filter(row=>row.state==='SMOKE_PASSED'&&row.report?.report_id&&row.report.version_id===row.version_id).length;
      section.append(node('p','readiness-note',`${passed} of ${rooms.length} current room versions have passing smoke-test reports.`),node('p','readiness-note',normal.state==='SMOKE_REQUIRED'?'Normal use is held for rooms without a trusted current report. Test remains available.':'Smoke tests cover the recorded inputs and configured gates; they do not establish general task quality.'));
      const details=node('details');details.append(node('summary','','Per-room reports and next tests'));
      for(const row of rooms){
        const card=node('article','readiness-report-row');card.append(node('h4','',row.label||row.room_id),node('p','',row.state==='SMOKE_PASSED'?'Current smoke test passed':row.state==='REPORT_INVALID'?'Report invalid · normal use held':'This version needs a smoke test'));
        if(row.reason)card.append(node('p','readiness-note',row.reason));
        if(row.report)card.append(action(row.state==='SMOKE_PASSED'?'View report':'View earlier report',()=>window.openDungeonRoomReport(row.room_id),errors));
        card.append(action('Test room',()=>window.openDungeonRoomTester(row.room_id),errors));details.append(card);
      }
      section.append(details);
    }
    section.append(action('Refresh report status',async()=>{await window.refreshDungeonRoomReports();badge.onclick();},errors));body.append(section);
  }
  badge.onclick=()=>{
    const board=editor()?.getMap()||current,report=board?.run_readiness,body=node('div','readiness-panel');
    const errors=node('p','readiness-error');errors.setAttribute('role','alert');errors.hidden=true;body.append(errors);
    if(!report||!['NEEDS_CONFIGURATION','READY_FOR_INPUTS'].includes(report.state)){
      body.append(node('p','','Readiness has not been reported by the server. This is not a ready state.'));
    }else{
      body.append(node('p','readiness-summary',report.state==='NEEDS_CONFIGURATION'?`${report.rooms_with_issues} of ${report.total_rooms} rooms have setup issues. Level issues are listed separately.`:'Configuration is ready for actual inputs.'),node('p','readiness-note',report.note));
      for(const issue of report.issues||[]){
        const card=node('article','readiness-issue');card.append(node('h3','',issue.label));
        const reasons=node('details');reasons.append(node('summary','','What needs attention'));
        for(const blocker of issue.blockers||[])reasons.append(node('p','',blocker));card.append(reasons);
        if(issue.room_id)card.append(action('Walk me through this room',()=>window.openDungeonRoomWorkshop(issue.room_id),errors));
        if(issue.room_id)card.append(action('Open room',async()=>{
          await editor().replace(editor().getMap(),issue.room_id);window.dungeonHUD.closeAll();await window.openDungeonRoom(issue.room_id);
        },errors));
        if(issue.level_id)card.append(action('Open level',()=>window.openDungeonLevel(issue.level_id),errors));
        body.append(card);
      }
      const inputs=node('details');inputs.append(node('summary','','Named inputs for this dungeon'));
      if(report.input_slots?.length){const list=node('ul');for(const path of report.input_slots)list.append(node('li','',path));inputs.append(list);}
      else inputs.append(node('p','readiness-note','Input bindings will be established during setup.'));body.append(inputs);
      body.append(node('p','readiness-note','This summary does not start a run, change acceptance checks, or establish task success.'));
    }
    smokeStatus(body,board,errors);
    window.dungeonHUD.showPopup('Dungeon readiness',body);
  };
  document.addEventListener('dungeon-board-updated',event=>{if(event.detail!==current||!matches(qualificationStatus,event.detail))qualificationStatus=null;render(event.detail);});
  render(editor()?.getMap());
})();
