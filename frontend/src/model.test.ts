import { describe, it, expect } from 'vitest';
import { nextAction, summarize, type Dashboard } from './model';
describe('incident workflow',()=>{
  it('permits only sequential actions',()=>{
    expect(nextAction('open')).toBe('acknowledge');
    expect(nextAction('acknowledged')).toBe('resolve');
    expect(nextAction('resolved')).toBeNull();
  });
  it('counts only unresolved incidents',()=>{
    const d={hosts:[{status:'healthy'},{status:'degraded'}],incidents:[{status:'open'},{status:'resolved'}]} as Dashboard;
    expect(summarize(d)).toEqual({hosts:2,healthy:1,active:1});
  });
});
