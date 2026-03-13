const API = window.location.origin;
let sessionId = null;
let isProcessing = false;
let auditLog = [];
let pendingFraud = null;

const AGENT_COLORS = {
    account: { color: '#3b82f6', bg: 'rgba(59,130,246,.12)', label: 'Account' },
    loan: { color: '#f59e0b', bg: 'rgba(245,158,11,.12)', label: 'Loan' },
    fraud: { color: '#ef4444', bg: 'rgba(239,68,68,.12)', label: 'Fraud' },
    compliance: { color: '#22c55e', bg: 'rgba(34,197,94,.12)', label: 'Compliance' },
};

function init() {
    sessionId = 'SES-' + Math.random().toString(36).substr(2, 6).toUpperCase();
    document.getElementById('sessionId').textContent = sessionId;
    onCustomerChange();
    checkApiHealth();

    // Set up chat page
    switchPage('chat');
}

function onCustomerChange() {
    const sel = document.getElementById('custPicker');
    const opt = sel.options[sel.selectedIndex];
    const seg = opt.dataset.seg;
    const score = opt.dataset.score;
    const segColors = { premium: '#a78bfa', retail: '#3b82f6', msme: '#f59e0b' };
    const c = segColors[seg] || '#3b82f6';
    document.getElementById('custInfo').innerHTML = `
        <span class="cust-tag" style="color:${c};border-color:${c}40">${seg}</span>
        <span class="cust-tag" style="color:${score > 750 ? '#22c55e' : score > 650 ? '#f59e0b' : '#ef4444'};border-color:rgba(255,255,255,.1)">
            Score: ${score}
        </span>`;
    sessionId = 'SES-' + Math.random().toString(36).substr(2, 6).toUpperCase();
    document.getElementById('sessionId').textContent = sessionId;
}

async function checkApiHealth() {
    const el = document.getElementById('apiStatus');
    try {
        const r = await fetch(`${API}/health`, { signal: AbortSignal.timeout(2000) });
        if (r.ok) {
            el.style.color = 'var(--green)';
            el.textContent = ' FastAPI connected';
        } else {
            throw new Error();
        }
    } catch {
        el.style.color = 'var(--text3)';
        el.textContent = ' Demo mode (mock responses)';
    }
}

function handleKey(e) {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendQuery(); }
}

function autoResize(el) {
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, 120) + 'px';
}

function sendQuick(el) {
    document.getElementById('queryInput').value = el.textContent.trim();
    sendQuery();
}

async function sendQuery() {
    const input = document.getElementById('queryInput');
    const query = input.value.trim();
    if (!query || isProcessing) return;

    const custId = document.getElementById('custPicker').value;
    const welcome = document.getElementById('welcome');
    if (welcome) welcome.remove();

    appendMessage('user', query);
    input.value = '';
    input.style.height = 'auto';

    isProcessing = true;
    document.getElementById('sendBtn').disabled = true;
    const typingEl = appendTyping();

    try {
        const response = await fetch(`${API}/query/stream`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ customer_id: custId, query, session_id: sessionId })
        });

        if (!response.ok) throw new Error('Network response was not ok');

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let messageDiv = null;
        let lineBuffer = "";

        typingEl.remove();

        while (true) {
            const { value, done } = await reader.read();
            if (done) break;

            lineBuffer += decoder.decode(value, { stream: true });
            const lines = lineBuffer.split('\n');
            lineBuffer = lines.pop();

            for (const line of lines) {
                if (line.startsWith('data: ')) {
                    const dataStr = line.substring(6).trim();
                    if (dataStr === '[DONE]') continue;

                    try {
                        const data = JSON.parse(dataStr);
                        if (data.node === 'router') {
                            updateActivityLog('router', 'complete', data.intents);
                        } else if (data.node === 'aggregator') {
                            if (!messageDiv) {
                                messageDiv = appendMessage('assistant', data.response, null, [], data.citations);
                            } else {
                                const bubble = messageDiv.querySelector('.msg-bubble');
                                if (bubble) bubble.textContent = data.response;
                                // Update citations
                                if (data.citations && data.citations.length) {
                                    let citeDiv = messageDiv.querySelector('.citations');
                                    if (!citeDiv) {
                                        citeDiv = document.createElement('div');
                                        citeDiv.className = 'citations';
                                        messageDiv.querySelector('.msg-body').appendChild(citeDiv);
                                    }
                                    citeDiv.innerHTML = `<span class="cite-label">Sources:</span>` + data.citations.map(c => `<span class="cite-item">${c}</span>`).join('');
                                }
                            }
                        } else {
                            updateActivityLog(data.node, 'complete');
                        }

                        if (data.requires_human) {
                            handleResponse(data, query);
                            return;
                        }
                    } catch (e) { console.error("Error parsing SSE:", e); }
                }
            }
        }
    } catch (err) {
        if (typingEl) typingEl.remove();
        appendMessage('assistant', ' Unable to process your request.');
        console.error(err);
    } finally {
        isProcessing = false;
        document.getElementById('sendBtn').disabled = false;
        document.getElementById('queryInput').focus();
    }
}

function updateActivityLog(node, status, intents = []) {
    const el = document.getElementById('agentActivity');
    if (!el) return;

    let text = `${node} node ${status}`;
    if (node === 'router' && intents.length) text = `Router identified: ${intents.join(', ')}`;

    const row = document.createElement('div');
    row.className = 'activity-row';
    row.innerHTML = `<div class="activity-dot done" style="background:var(--green)"></div><span>${text}</span>`;
    el.appendChild(row);
}

function handleResponse(data, query) {
    auditLog.push(data);
    document.getElementById('auditCount').textContent = auditLog.length;

    if (data.requires_human) {
        pendingFraud = data;
        const currentFraud = parseInt(document.getElementById('fraudCount').textContent || '0');
        document.getElementById('fraudCount').textContent = currentFraud + 1;
        showFraudBanner(data);
        appendFraudCard(data);
        return;
    }

    appendMessage(
        'assistant',
        data.final_response,
        null,
        data.agents_ran,
        data.citations,
        data.execution_log,
        data
    );
}

function appendMessage(role, text, name, agents = [], citations = [], log = [], data = null) {
    const msgs = document.getElementById('messages');
    const div = document.createElement('div');
    div.className = `msg ${role}`;

    const avatar = `<div class="msg-avatar">${role === 'user' ? '👤' : '🤖'}</div>`;
    const bubble = `<div class="msg-bubble">${escHtml(text)}</div>`;

    let badges = '';
    if (agents && agents.length) {
        badges = agents.map(a => {
            const ag = AGENT_COLORS[a] || { color: '#64748b', bg: 'rgba(100,116,139,.12)', label: a };
            return `<span class="agent-badge" style="color:${ag.color};border-color:${ag.color}40;background:${ag.bg}">
                <span>🤖</span>${ag.label}
            </span>`;
        }).join('');
    }

    let meta = '';
    if ((agents && agents.length) || data) {
        const latency = data?.latency_ms ? `<span class="meta-label">${data.latency_ms}ms</span>` : '';
        const mcp = data?.mcp_calls ? `<span class="meta-label">${data.mcp_calls} MCP calls</span>` : '';
        meta = `<div class="msg-meta">${badges}${latency}${mcp}</div>`;
    }

    let citeHtml = '';
    if (citations && citations.length) {
        const items = citations.map(c => `<span class="cite-item">${c}</span>`).join('');
        citeHtml = `<div class="citations">
            <span class="cite-label">Sources:</span>${items}
        </div>`;
    }

    let auditHtml = '';
    if (log && log.length) {
        const rows = log.map(l => `<div class="audit-row audit-ok">${escHtml(l)}</div>`).join('');
        auditHtml = `<div class="audit-drawer">
            <div class="audit-toggle" onclick="toggleAudit(this)">
                <span>⚡</span> Execution log (${log.length} steps)
                <span class="arrow" style="margin-left:auto">▼</span>
            </div>
            <div class="audit-content">${rows}</div>
        </div>`;
    }

    div.innerHTML = `${avatar}<div class="msg-body">${bubble}${meta}${citeHtml}${auditHtml}</div>`;
    msgs.appendChild(div);
    msgs.scrollTop = msgs.scrollHeight;
    return div;
}

function appendTyping() {
    const msgs = document.getElementById('messages');
    const div = document.createElement('div');
    div.className = 'typing';
    div.innerHTML = `
        <div class="msg-avatar" style="background:linear-gradient(135deg,#3b82f6,#14b8a6)">🤖</div>
        <div>
            <div class="agent-activity" id="agentActivity">
                <div class="activity-row">
                    <div class="activity-dot running" style="background:#3b82f6"></div>
                    <span>Router classifying query...</span>
                </div>
            </div>
        </div>`;
    msgs.appendChild(div);
    msgs.scrollTop = msgs.scrollHeight;

    const steps = [
        [600, '#f59e0b', 'Dispatching agents...'],
        [1200, '#22c55e', 'Calling MCP tools...'],
        [1800, '#a78bfa', 'Querying Knowledge Graph...'],
        [2400, '#14b8a6', 'Aggregating response...'],
    ];
    steps.forEach(([delay, color, text]) => {
        setTimeout(() => {
            const el = document.getElementById('agentActivity');
            if (el) {
                el.innerHTML += `<div class="activity-row">
                    <div class="activity-dot running" style="background:${color}"></div>
                    <span>${text}</span></div>`;
                msgs.scrollTop = msgs.scrollHeight;
            }
        }, delay);
    });

    return div;
}

function appendFraudCard(data) {
    const msgs = document.getElementById('messages');
    const div = document.createElement('div');
    div.className = 'msg assistant';
    div.id = 'fraudCard';
    div.innerHTML = `
        <div class="msg-avatar" style="background:linear-gradient(135deg,#ef4444,#f97316)">🚨</div>
        <div class="msg-body">
            <div class="fraud-card">
                <div class="fraud-card-title">
                    <span>⚠️ </span> Suspicious Activity Detected
                </div>
                <div class="fraud-card-body">
                    This query has been flagged for urgent human review due to suspected fraudulent activity.
                    Risk level: <strong style="color:#fca5a5">HIGH</strong><br>
                    Session: <code style="font-family:'JetBrains Mono',monospace;font-size:10px">${data.session_id}</code>
                </div>
                <div class="fraud-actions">
                    <button class="btn-approve" onclick="resumeSession(true)">✅ Confirm & Secure Account</button>
                    <button class="btn-reject" onclick="resumeSession(false)">❌ Dismiss Alert</button>
                </div>
            </div>
        </div>`;
    msgs.appendChild(div);
    msgs.scrollTop = msgs.scrollHeight;
}

function showFraudBanner(data) {
    const banner = document.getElementById('fraudBanner');
    document.getElementById('fraudBannerText').textContent = `🚨 Fraud alert triggered for session ${data.session_id} - awaiting review`;
    banner.classList.add('visible');
}

async function resumeSession(approved) {
    if (!pendingFraud) return;
    const card = document.getElementById('fraudCard');
    try {
        const r = await fetch(`${API}/resume/${pendingFraud.session_id}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ approved, reviewer_id: 'ops_team' }),
        });
        const d = await r.json();
        if (card) card.remove();
        document.getElementById('fraudBanner').classList.remove('visible');
        pendingFraud = null;
        appendMessage('assistant', d.final_response, null, ['fraud'], ['fraud_mcp.get_fraud_alerts']);
    } catch (e) {
        console.error(e);
    }
}

function toggleAudit(el) {
    el.classList.toggle('open');
    el.nextElementSibling.classList.toggle('open');
}

async function switchPage(pageId) {
    document.querySelectorAll('.nav-item').forEach(el => el.classList.remove('active'));
    // If event is available (from direct click)
    if (window.event && window.event.currentTarget && window.event.currentTarget.classList.contains('nav-item')) {
        window.event.currentTarget.classList.add('active');
    } else {
        // Find nav item manually for programmatic calls
        const labels = { 'chat': 'Chat', 'fraud': 'Fraud Monitor', 'audit': 'Audit Trail', 'graph': 'Agent Graph', 'health': 'System Health' };
        document.querySelectorAll('.nav-item').forEach(el => {
            if (el.querySelector('.nav-label')?.textContent === labels[pageId]) el.classList.add('active');
        });
    }

    document.querySelectorAll('.page-content').forEach(el => el.style.display = 'none');
    const target = document.getElementById(pageId + 'Page');
    if (target) {
        target.style.display = (pageId === 'chat') ? 'flex' : 'block';
        if (pageId === 'graph') {
            await renderGraph();
        } else if (pageId !== 'chat') {
            await loadTabData(pageId);
        }
    }
}

async function renderGraph() {
    const cyEl = document.getElementById('cy');
    if (!cyEl) {
        console.error("Graph container not found");
        return;
    }

    try {
        const r = await fetch(`${API}/api/system/graph`);
        if (!r.ok) throw new Error(`API error: ${r.status}`);
        
        const data = await r.json();
        console.log("Graph data loaded:", data);

        // Ensure container has proper dimensions
        cyEl.style.width = '100%';
        cyEl.style.height = '600px';
        cyEl.style.display = 'block';

        const cy = cytoscape({
            container: cyEl,
            elements: [
                ...data.nodes.map(n => ({ data: { id: n.id, label: n.label } })),
                ...data.edges.map(e => ({ data: { source: e.from, target: e.to, label: e.label || '' } }))
            ],
            style: [
                {
                    selector: 'node',
                    style: {
                        'background-color': '#1e293b',
                        'label': 'data(label)',
                        'color': '#f8fafc',
                        'font-family': 'Inter, system-ui, sans-serif',
                        'font-size': '12px',
                        'text-valign': 'center',
                        'text-halign': 'center',
                        'width': '120px',
                        'height': '45px',
                        'shape': 'round-rectangle',
                        'border-width': 2,
                        'border-color': '#3b82f6'
                    }
                },
                {
                    selector: 'edge',
                    style: {
                        'width': 2,
                        'line-color': '#475569',
                        'target-arrow-color': '#475569',
                        'target-arrow-shape': 'triangle',
                        'curve-style': 'bezier',
                        'label': 'data(label)',
                        'font-size': '10px',
                        'color': '#94a3b8',
                        'text-rotation': 'autorotate',
                        'text-margin-y': -10
                    }
                }
            ],
            layout: {
                name: 'breadthfirst',
                directed: true,
                padding: 40
            }
        });

        // Fit graph to viewport
        cy.fit();
        console.log("Graph rendered successfully");

    } catch (e) {
        console.error("Graph render error:", e);
        cyEl.innerHTML = '<div style="color: var(--text3); padding: 20px; text-align: center;">Failed to load system graph: ' + e.message + '</div>';
    }
}

async function loadTabData(pageId) {
    try {
        const endpoints = { 'fraud': `${API}/api/fraud/alerts`, 'audit': `${API}/api/audit/logs`, 'health': `${API}/health` };
        if (!endpoints[pageId]) return;

        const r = await fetch(endpoints[pageId]);
        const data = await r.json();

        if (pageId === 'fraud') {
            const list = document.getElementById('fraudList');
            list.innerHTML = data.length ? data.map(a => `
                <div class='fraud-card' style='margin-bottom: 10px;'>
                    <div class='fraud-card-title'>Session: ${a.session_id} - Risk: ${a.risk_level}</div>
                    <div class='fraud-card-body' style='color: var(--text2)'>
                        Customer: ${a.customer_id}<br>Query: ${a.query}<br>Status: ${a.status}
                    </div>
                </div>
            `).join('') : '<div style="color: var(--text3)">No active fraud alerts.</div>';
        } else if (pageId === 'audit') {
            const list = document.getElementById('auditList');
            list.innerHTML = data.length ? data.map(l => `
                <div class='audit-drawer' style='margin-bottom: 10px; background: var(--surf2)'>
                    <div class='audit-toggle open' style='border-bottom: 1px solid var(--border); padding: 10px; color: var(--text)'>
                        Session: ${l.session_id} - ${l.query.substring(0, 60)}...
                    </div>
                    <div class='audit-content open' style='padding: 10px;'>
                        ${l.execution_log.map(step => `<div class='audit-row audit-ok'>${escHtml(step)}</div>`).join('')}
                    </div>
                </div>
            `).join('') : '<div style="color: var(--text3)">No audit logs available yet.</div>';
        } else if (pageId === 'health') {
            const status = document.getElementById('healthStatus');
            status.innerHTML = `
                <div style='background: var(--surf2); padding: 20px; border-radius:12px; border: 1px solid var(--border)'>
                    <div style='font-size: 18px; margin-bottom: 10px; color: var(--text)'>Status: <span style='color: ${data.status === "ok" ? "var(--green)" : "var(--red)"}'>${data.status.toUpperCase()}</span></div>
                    <div style='display: grid; grid-template-columns: 1fr 1fr; gap: 10px;'>
                        ${Object.entries(data.mcp_servers || {}).map(([s, st]) => `
                            <div style='display:flex; justify-content: space-between; padding: 12px; background: var(--surf); border-radius: 6px; border: 1px solid var(--border)'>
                                <span style='color: var(--text2)'>${s}</span>
                                <span style='color: ${st === "online" ? "var(--green)" : "var(--red)"}; font-weight: 500;'>${st}</span>
                            </div>
                        `).join('')}
                    </div>
                </div>
            `;
        }
    } catch (err) { console.error(err); }
}

function escHtml(str) {
    if (!str) return '';
    return String(str)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>');
}

async function mockResponse(custId, query) {
    await new Promise(r => setTimeout(r, 2000));
    return {
        session_id: sessionId, customer_id: custId, query,
        final_response: "This is a fallback mock response since the API is unreachable.",
        requires_human: false, agents_ran: ['account'], risk_level: 'low',
        mcp_calls: 1, execution_log: ['[mock] agent started', '[mock] agent finished'],
        citations: ['mock_mcp.tool'], latency_ms: 2000
    };
}

window.onload = init;
