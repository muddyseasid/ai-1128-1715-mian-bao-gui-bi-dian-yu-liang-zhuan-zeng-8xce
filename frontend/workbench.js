import {draw} from './data-visual.js';

const $ = id => document.getElementById(id);
const statusNames = {scheduled: '已安排', queued: '候补', held: '留置'};
const reasons = {
  assigned:'通过规则校验', custody_locked:'原单处于保护期', missing_clearance:'签认依据未齐', missed_window:'作业时窗已过',
  requires_evidence:'读数待补查', budget_exhausted:'额度已满', area_limit:'片区额度已满', cohort_limit:'分类额度已满',
  unknown_or_sparse_cohort:'分类样本不足', insufficient_readings:'关键读数缺失', outlying_signals:'多项读数超出历史范围',
  local_baseline_better:'该类使用历史基线', baseline_better:'使用历史基线', holdout_too_small:'回验样本不足',
};
const getReason = value => reasons[value] || (value?.startsWith('channel_exhausted') ? '专用渠道用满' : '按单据保护规则留置');
const format = n => typeof n === 'number' ? new Intl.NumberFormat('zh-CN', {maximumFractionDigits: 2}).format(n) : '—';
let preview, picked, requestCount = 0, detailCount = 0;

function node(tag, text, cls){
  const element = document.createElement(tag);
  if(text != null) element.textContent = text;
  if(cls) element.className = cls;
  return element;
}

async function api(path, options){
  const result = await fetch(path, options);
  const data = await result.json();
  if(!result.ok){
    const messages = {register_changed:'登记台账已有新版本，请重算后复核。', plan_changed:'计划内容已更新，请重算。', nothing_to_publish:'当前计划没有可签发的单据。', invalid_operator:'请填写有效签发人。'};
    throw new Error(messages[data.detail] || (typeof data.detail === 'string' ? data.detail : '服务暂时无法处理此请求。'));
  }
  return data;
}

function filtered(){
  if(!preview) return [];
  return preview.plan.rows.filter(row => $('filter').value === 'all' || $('filter').value === row.status);
}

function renderList(){
  const rows = filtered();
  $('list').replaceChildren();
  if(!rows.length) $('list').append(node('li', '当前筛选下没有单据。', 'empty'));
  for(const row of rows){
    const line = node('li');
    const button = node('button', null, 'ticket');
    button.type = 'button';
    button.dataset.key = row.key;
    button.setAttribute('aria-pressed', String(row.key===picked));
    const identity = node('span', null, 'object');
    identity.append(node('strong', row.key), node('small', row.cohort));
    button.append(identity, node('span', format(row.forecast), 'reading'), node('span', statusNames[row.status], `badge ${row.status}`));
    button.addEventListener('click', () => select(row.key));
    line.append(button);
    $('list').append(line);
  }
  $('shown').textContent = `${rows.length} 张`;
  draw($('plot'), rows, preview, select);
}

function pair(parent, label, value){
  parent.append(node('dt', label), node('dd', value));
}

async function select(key){
  const ticket = preview.plan.rows.find(row => row.key===key);
  if(!ticket) return;
  const serial = ++detailCount;
  picked = key;
  $('detail-key').textContent = key;
  $('detail').setAttribute('aria-busy', 'true');
  for(const button of $('list').querySelectorAll('button')) button.setAttribute('aria-pressed', String(button.dataset.key===key));
  try {
    const data = await api(`/api/tickets/${encodeURIComponent(key)}`);
    if(serial!==detailCount) return;
    const details = node('dl');
    pair(details, '片区 / 分类', `${data.area} · ${data.cohort}`);
    pair(details, statusNames[ticket.status], getReason(ticket.reason));
    pair(details, '作业约束', ticket.rule);
    pair(details, '需求量', `${ticket.demand} · ${ticket.costs.join(' / ')}`);
    pair(details, preview.target, `${format(ticket.forecast)} (${format(ticket.lower)}–${format(ticket.upper)})`);
    pair(details, '距截止', `${format(ticket.remaining_hours)} 小时`);
    pair(details, '单据修订', `R${data.evidence.revision}`);
    if(data.review.fallback) pair(details, '预测依据', getReason(data.review.fallback));
    for(const [label,value] of Object.entries(data.measurements)) pair(details, label, format(value));
    for(const item of data.indicators) pair(details, item.label, `${format(item.value)}${item.uses_imputation ? ' · 含补值' : ''}`);
    const proof = ticket.operational_evidence;
    if(Object.keys(proof.quantities).length) pair(details, proof.name, Object.values(proof.quantities).map(format).join(' / '));
    const biggest = data.estimator.effects[0];
    if(biggest) pair(details, '主要读数影响', `${biggest.signal} ${format(biggest.delta)}`);
    $('detail').replaceChildren(details);
  } catch(error){
    if(serial===detailCount) $('detail').replaceChildren(node('p', error.message));
  } finally {
    if(serial===detailCount) $('detail').setAttribute('aria-busy', 'false');
  }
}

function stats(){
  const {audit} = preview.plan;
  $('scheduled').textContent = audit.counts.scheduled;
  $('queued').textContent = audit.counts.queued;
  $('held').textContent = audit.counts.held;
  $('spent').textContent = `${audit.spent} / ${audit.capacity}`;
  $('version').textContent = `登记 V${preview.version} · 回验 ${preview.backcheck.overall.count} 单`;
  $('csv').href = `/api/plan.csv?budget=${preview.plan.budget}`;
  $('publish').disabled = audit.counts.scheduled===0;
  const review = node('dl');
  pair(review,'误差指标',preview.backcheck.metric);
  pair(review,'模型 / 历史基线',`${format(preview.backcheck.overall.model_loss)} / ${format(preview.backcheck.overall.baseline_loss)}`);
  pair(review,'历史高风险覆盖',`${preview.replay.model.exposed-preview.replay.model.missed} / ${preview.replay.model.exposed}`);
  preview.channels.forEach((channel,index) => pair(review,channel,`${audit.channels_used[index]} 已用 · ${audit.reserved[index]} 留储 · ${audit.channels_remaining[index]} 余量`));
  $('evidence').replaceChildren(review);
}

async function refresh(budget){
  const sequence = ++requestCount;
  ++detailCount;
  $('recalc').disabled = true;
  $('publish').disabled = true;
  $('message').textContent = '正在计算…';
  try {
    const result = await api(`/api/plan?budget=${budget}`);
    if(sequence!==requestCount) return;
    preview = result;
    $('message').textContent = `已按 ${preview.plan.budget} 额度计算`;
    stats();
    renderList();
    const key = filtered().find(row => row.key===picked)?.key || filtered()[0]?.key || preview.plan.rows[0]?.key;
    if(key) await select(key);
  } catch(error){
    if(sequence===requestCount) $('message').textContent = error.message;
  } finally {
    if(sequence===requestCount) $('recalc').disabled = false;
  }
}

$('plan-form').addEventListener('submit', event => {
  event.preventDefault();
  refresh($('budget').value);
});
$('filter').addEventListener('change', () => {
  renderList();
  const rows = filtered();
  if(rows.length && !rows.some(row => row.key===picked)) select(rows[0].key);
});
$('signature').addEventListener('submit', async event => {
  event.preventDefault();
  if(!preview) return;
  const requested = preview;
  $('publish').disabled = true;
  $('recalc').disabled = true;
  $('message').textContent = '正在登记…';
  try {
    const args = {budget: requested.plan.budget, expected_version: requested.version, document: requested.document, operator: $('operator').value.trim()};
    const reply = await api('/api/releases',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(args)});
    const saved = await api(`/api/releases/${reply.version}`);
    const state = await api('/healthz');
    if(saved.release.document!==requested.document) throw new Error('保存结果和预览校验码不一致。');
    preview.version = state.version;
    $('issued').textContent = `${reply.replay ? '已登记版本' : '签发成功'} V${reply.version} · ${reply.item_count} 张`;
    $('message').textContent = '签发记录已核对';
    stats();
  } catch(error){
    $('message').textContent = error.message;
  } finally {
    $('recalc').disabled = false;
    $('publish').disabled = preview.plan.audit.counts.scheduled===0;
  }
});
refresh($('budget').value);

const verdictNames = {offset:'两边都选中，抵消', booked:'有回执，差额入账', pending:'缺回执，本次挂起待核'};
const receiptNames = {matured:'回执已到', late_receipt:'回执迟到', no_receipt:'无回执', conflicting_receipts:'回执互相矛盾', premature_receipt:'回执早于读数'};
const directionNames = {gain:'增量', shortfall:'亏空'};

function settlementCutoffValue(){
  const text = $('cutoff').value;
  return text ? new Date(text).toISOString() : null;
}

async function settlementRefresh(){
  const cutoff = settlementCutoffValue();
  const budget = preview ? preview.plan.budget : $('budget').value;
  const query = new URLSearchParams({budget: String(budget)});
  if(cutoff) query.set('cutoff', cutoff);
  $('settle').disabled = true;
  try {
    const data = await api(`/api/settlements?${query}`);
    const statement = data.statement;
    const block = node('dl');
    pair(block, '对照窗口', `${statement.window.start.slice(0,10)} → ${statement.window.end.slice(0,10)}`);
    pair(block, '回执截止', statement.cutoff);
    pair(block, '训练 / 回验 / 结算', `${statement.training_size} / ${statement.holdout_size} / ${data.dataset.settlement} 单`);
    pair(block, '两边抵消', `${statement.counts.offset || 0} 单`);
    pair(block, '本次入账', `${statement.booked.gain_pieces} 增量 · ${statement.booked.shortfall_pieces} 亏空 → 净 ${statement.booked.net_pieces} 件`);
    pair(block, '待核差额', statement.certified ? '无' : `${statement.pending.net_expected_pieces} 件（${statement.counts.pending_gain || 0} 增量 · ${statement.counts.pending_shortfall || 0} 亏空）`);
    const lines = statement.lines.filter(line => line.verdict !== 'offset');
    const journal = node('ul', null, 'settlement-lines');
    journal.setAttribute('aria-label', '差额明细');
    if(!lines.length) journal.append(node('li', '本次没有单边差额，全部抵消。', 'empty'));
    for(const line of lines){
      const item = node('li');
      item.append(node('strong', `${line.key} · ${directionNames[line.direction] || line.direction}`),
        node('span', `${verdictNames[line.verdict] || line.verdict} · ${receiptNames[line.receipt_state] || line.receipt_state}`),
        node('span', line.verdict === 'booked' ? `${format(line.pieces)} 件` : `预计 ${format(line.side === 'model' ? line.forecast : line.baseline)} 件`, `settlement-amount ${line.verdict}`));
      journal.append(item);
    }
    const summary = node('div');
    summary.append(block, journal);
    $('settlement').replaceChildren(summary);
    $('settlement').dataset.document = data.document;
    $('settlement').dataset.version = String(data.version);
    signSettlementButton.disabled = !statement.lines.some(line => line.verdict === 'booked');
    return data;
  } catch(error){
    $('settlement').replaceChildren(node('p', error.message));
    return null;
  } finally {
    $('settle').disabled = false;
  }
}

$('settlement-form').addEventListener('submit', event => {
  event.preventDefault();
  settlementRefresh();
});

const signSettlementButton = node('button', '登记结算签发', 'primary');
signSettlementButton.type = 'button';
signSettlementButton.id = 'sign-settlement';
signSettlementButton.disabled = true;
document.querySelector('#settlement-section .panel-head').append(signSettlementButton);
signSettlementButton.addEventListener('click', async () => {
  const box = $('settlement');
  const document = box.dataset.document;
  const version = Number(box.dataset.version);
  const operator = $('operator').value.trim();
  if(!document){ $('settled').textContent = '先重算结算单。'; return; }
  if(!operator){ $('settled').textContent = '请填写签发人。'; return; }
  signSettlementButton.disabled = true;
  try {
    const reply = await api('/api/settlements',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({budget: preview ? preview.plan.budget : Number($('budget').value), cutoff: settlementCutoffValue(),
        expected_version: version, document, operator})});
    const saved = await api(`/api/settlements/${reply.version}`);
    if(saved.settlement.document !== document) throw new Error('保存结果和预览校验码不一致。');
    const summary = await api(`/api/settlements/${reply.version}/summary`);
    $('settled').textContent = `${reply.replay ? '已登记结算' : '结算签发成功'} V${reply.version} · 入账 ${summary.counts.booked_lines} 项 · 待核差额 ${summary.pending.net_expected_pieces}`;
  } catch(error){
    $('settled').textContent = error.message;
  } finally {
    signSettlementButton.disabled = false;
  }
});
settlementRefresh();
