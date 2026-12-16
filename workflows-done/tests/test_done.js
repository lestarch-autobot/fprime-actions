// Run: node workflows-done/tests/test_done.js
const assert = require('assert');
const {triggerList,decide}=require('../done.js');
assert.deepStrictEqual(triggerList("on:\n  workflow_run:\n    types: [completed]\n    workflows: [ 'A b', C ] # x\n  push:\n"),["A b","C"]);
assert.deepStrictEqual(triggerList("on:\n  push:\n"),[]);
const r=(name,status,event='pull_request',created_at='1',repo='o/r')=>({name,status,event,created_at,head_repository:{full_name:repo}});
assert(decide([r('A','completed'),r('B','completed')],['A','B','C']).done);
assert(!decide([r('A','completed'),r('B','in_progress')],['A','B']).done);
assert(!decide([r('A','completed')],['A','B'],{requireAll:true}).done);
assert(decide([r('A','completed'),r('B','queued','push')],['A','B'],{events:['pull_request']}).done);
assert(decide([r('A','in_progress','pull_request','1','x/y'),r('A','completed')],['A'],{headRepository:'o/r'}).done);
assert(!decide([r('A','completed','schedule','1'),r('A','in_progress','schedule','2')],['A']).done);
assert(decide([r('A','in_progress','schedule','1'),r('A','completed','schedule','2')],['A']).done);
assert.deepStrictEqual(
  triggerList('on:\n  workflow_run:\n    workflows:\n      - "Framework"\n      # note\n      - Ref  # last\n    types: [completed]\n'),
  ['Framework', 'Ref']);
console.log('ok');
