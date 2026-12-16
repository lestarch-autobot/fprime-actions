// Whether every listed workflow's run of a commit has finished.  Used to act once per full
// CI run (a pull-request summary, the run-for-record) from a workflow_run trigger, which fires
// as each workflow finishes.

/** Names in the `workflow_run: workflows:` list of a workflow file's text. */
function triggerList(text) {
  const lines = text.split(/\r?\n/);
  const start = lines.findIndex(l => /^\s+workflow_run:\s*(#.*)?$/.test(l));
  if (start < 0) return [];
  const indent = lines[start].search(/\S/);
  const clean = n => n.replace(/\s+#.*$/, '').trim().replace(/^(["'])(.*)\1$/, '$2');
  for (let i = start + 1; i < lines.length; i++) {
    const line = lines[i];
    if (!line.trim() || line.trim().startsWith('#')) continue;
    if (line.search(/\S/) <= indent) break;
    const inline = /^\s*workflows:\s*\[(.*)\]\s*(#.*)?$/.exec(line);
    if (inline) return inline[1].split(',').map(clean).filter(Boolean);
    if (/^\s*workflows:\s*(#.*)?$/.test(line)) {
      const names = [];
      for (let j = i + 1; j < lines.length; j++) {
        const item = /^\s*-\s+(.*)$/.exec(lines[j]);
        if (item) names.push(clean(item[1]));
        else if (lines[j].trim() && !lines[j].trim().startsWith('#')) break;
      }
      return names.filter(Boolean);
    }
  }
  return [];
}

/**
 * runs: workflow runs of the commit ({name, status, event, created_at, head_repository}).
 * Returns {done, running, absent}: the latest run of each wanted workflow decides.  A workflow
 * with no run is ignored (it does not run for this commit) unless requireAll.  Runs started
 * before `since` (ISO time) do not count: an earlier night's run of the same commit.
 */
function decide(runs, wanted, { events = [], headRepository = '', requireAll = false, since = '' } = {}) {
  const latest = new Map();
  for (const run of runs) {
    if (!wanted.includes(run.name)) continue;
    if (since && String(run.run_started_at || run.created_at) < since) continue;
    if (events.length && !events.includes(run.event)) continue;
    if (headRepository && (!run.head_repository || run.head_repository.full_name !== headRepository)) continue;
    const seen = latest.get(run.name);
    if (!seen || String(run.created_at) > String(seen.created_at)) latest.set(run.name, run);
  }
  const running = wanted.filter(n => latest.has(n) && latest.get(n).status !== 'completed');
  const absent = wanted.filter(n => !latest.has(n));
  return { done: running.length === 0 && !(requireAll && absent.length), running, absent };
}

async function main({ github, context, core }) {
  const env = process.env;
  const { owner, repo } = context.repo;
  let wanted = env.WORKFLOWS.split('\n').map(n => n.trim()).filter(Boolean);
  if (!wanted.length) {
    const [path, ref] = env.GITHUB_WORKFLOW_REF.split('/').slice(2).join('/').split('@');
    const file = await github.rest.repos.getContent({ owner, repo, path, ref });
    wanted = triggerList(Buffer.from(file.data.content, 'base64').toString('utf8'));
    if (!wanted.length) throw new Error(`no workflow_run list in ${path}`);
  }
  const events = env.EVENTS.split(',').map(e => e.trim()).filter(Boolean);
  const runs = await github.paginate(github.rest.actions.listWorkflowRunsForRepo,
    { owner, repo, head_sha: env.COMMIT, per_page: 100 });
  const hours = Number(env.MAX_AGE_HOURS || 0);
  if (Number.isNaN(hours) || hours < 0) throw new Error(`max-age-hours must be a number, got ${env.MAX_AGE_HOURS}`);
  const since = hours > 0 ? new Date(Date.now() - hours * 3600000).toISOString().replace(/\.\d+Z$/, 'Z') : '';
  const result = decide(runs, wanted,
    { events, headRepository: env.HEAD_REPOSITORY, requireAll: env.REQUIRE_ALL === 'true', since });
  const waiting = result.running.concat(env.REQUIRE_ALL === 'true' ? result.absent : []);
  if (!result.done) core.notice(`Waiting for ${waiting.length} workflow(s) of ${env.COMMIT.slice(0, 12)}: ${waiting.join(', ')}.`);
  core.setOutput('done', String(result.done));
  core.setOutput('workflows', wanted.join('\n'));
  core.setOutput('waiting', waiting.join(', '));
}

module.exports = { triggerList, decide, main };
