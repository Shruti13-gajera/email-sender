document.addEventListener('DOMContentLoaded', () => {
    const statusDot = document.getElementById('status-indicator');
    const statusText = document.getElementById('status-text');
    const startBtn = document.getElementById('start-btn');
    const stopBtn = document.getElementById('stop-btn');
    const autoRecoveryToggle = document.getElementById('auto-recovery-toggle');
    const accountsGrid = document.getElementById('accounts-grid');
    const logViewer = document.getElementById('log-viewer');
    const totalSentEl = document.getElementById('total-sent-today');
    const successRateEl = document.getElementById('success-rate');
    const rampDayEl = document.getElementById('ramp-day');
    const accountCountEl = document.getElementById('account-count');
    const receiverCountEl = document.getElementById('receiver-count');
    const toastContainer = document.getElementById('toast-container');

    // Receiver Management Elements
    const toggleReceiverFormBtn = document.getElementById('toggle-receiver-form');
    const addReceiverForm = document.getElementById('add-receiver-form');
    const receiverNameInput = document.getElementById('receiver-name');
    const receiverEmailInput = document.getElementById('receiver-email');
    const receiversList = document.getElementById('receivers-list');

    let isRunning = false;
    let pollInterval = 5000;
    let isOffline = false;

    // Modal Elements
    const editModal = document.getElementById('edit-account-modal');
    const editForm = document.getElementById('edit-account-form');
    const closeEditModalBtn = document.getElementById('close-modal');
    const editEmailInput = document.getElementById('edit-account-email');
    const editNameInput = document.getElementById('edit-account-name');
    const editCompanyInput = document.getElementById('edit-account-company');

    // Fetch initial status
    refreshAll();

    // Poll for updates
    setInterval(refreshAll, pollInterval);

    async function refreshAll() {
        const success = await checkStatus();
        if (success) {
            fetchAccounts();
            fetchStats();
            fetchLogs();
            fetchReceivers();
            if (isOffline) {
                isOffline = false;
                showToast('Connection restored', 'success');
            }
        } else if (!isOffline) {
            isOffline = true;
            showToast('Lost connection to server', 'error');
            statusText.innerText = 'DISCONNECTED';
            statusDot.classList.remove('running', 'idle');
        }
    }

    // Event Listeners
    startBtn.addEventListener('click', async () => {
        const originalText = startBtn.innerHTML;
        try {
            startBtn.disabled = true;
            startBtn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> STARTING...';
            
            const resp = await fetch('/api/start', { method: 'POST' });
            const data = await resp.json();
            
            if (resp.ok) {
                showToast('Warm-up engine ignited', 'success');
                // Wait a moment for process to settle before checking status
                setTimeout(checkStatus, 1000);
            } else {
                showToast(data.message || 'Failed to start', 'error');
                startBtn.disabled = false;
                startBtn.innerHTML = originalText;
            }
        } catch (err) {
            showToast('Network error during startup', 'error');
            startBtn.disabled = false;
            startBtn.innerHTML = originalText;
        }
    });

    stopBtn.addEventListener('click', async () => {
        const originalText = stopBtn.innerHTML;
        try {
            stopBtn.disabled = true;
            stopBtn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> STOPPING...';
            
            const resp = await fetch('/api/stop', { method: 'POST' });
            const data = await resp.json();
            
            if (resp.ok) {
                showToast('Warm-up engine stopped', 'warning');
                setTimeout(checkStatus, 1000);
            } else {
                showToast(data.message || 'Failed to stop', 'error');
                stopBtn.disabled = false;
                stopBtn.innerHTML = originalText;
            }
        } catch (err) {
            showToast('Network error during shutdown', 'error');
            stopBtn.disabled = false;
            stopBtn.innerHTML = originalText;
        }
    });

    autoRecoveryToggle.addEventListener('change', async () => {
        try {
            const resp = await fetch('/api/settings', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ auto_recovery: autoRecoveryToggle.checked })
            });
            if (resp.ok) {
                showToast(`Auto-recovery ${autoRecoveryToggle.checked ? 'enabled' : 'disabled'}`, 'success');
            }
        } catch (err) {
            showToast('Failed to update settings', 'error');
            autoRecoveryToggle.checked = !autoRecoveryToggle.checked; // Revert
        }
    });

    // Receiver Form Toggle
    toggleReceiverFormBtn.addEventListener('click', () => {
        addReceiverForm.classList.toggle('hidden');
        toggleReceiverFormBtn.innerHTML = addReceiverForm.classList.contains('hidden')
            ? '<i class="fas fa-user-plus"></i> ADD NEW'
            : '<i class="fas fa-times"></i> CANCEL';
    });

    // Add Receiver Submission
    addReceiverForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const name = receiverNameInput.value.trim();
        const email = receiverEmailInput.value.trim();

        try {
            const resp = await fetch('/api/receivers', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ name, email })
            });
            const data = await resp.json();

            if (resp.ok) {
                showToast('Receiver added to address book', 'success');
                receiverNameInput.value = '';
                receiverEmailInput.value = '';
                addReceiverForm.classList.add('hidden');
                toggleReceiverFormBtn.innerHTML = '<i class="fas fa-user-plus"></i> ADD NEW';
                fetchReceivers();
            } else {
                showToast(data.message || 'Failed to add receiver', 'error');
            }
        } catch (err) {
            showToast('Network error while adding receiver', 'error');
        }
    });

    async function checkStatus() {
        try {
            const resp = await fetch('/api/status');
            if (!resp.ok) return false;

            const data = await resp.json();

            isRunning = data.status === 'running';
            if (autoRecoveryToggle) autoRecoveryToggle.checked = data.auto_recovery;

            if (isRunning) {
                statusDot.className = 'status-indicator running';
                statusText.innerText = 'LIVE';
                startBtn.classList.add('hidden');
                stopBtn.classList.remove('hidden');
            } else {
                statusDot.className = 'status-indicator idle';
                statusText.innerText = 'IDLE';
                startBtn.classList.remove('hidden');
                stopBtn.classList.add('hidden');
            }
            return true;
        } catch (err) {
            return false;
        }
    }

    async function fetchAccounts() {
        try {
            const resp = await fetch('/api/accounts');
            if (!resp.ok) return;
            const accounts = await resp.json();

            accountCountEl.innerText = accounts.length;

            accountsGrid.innerHTML = accounts.map(acc => {
                const percentage = Math.min(100, (acc.sent_today / acc.limit_today) * 100);
                return `
                <div class="account-card" id="acc-${acc.email.replace(/[@.]/g, '-')}">
                    <div class="acc-header">
                        <div class="acc-info">
                            <h4>${acc.email}</h4>
                            <p>${acc.name} | ${acc.company || 'Private'}</p>
                        </div>
                        <div class="acc-actions">
                            <button onclick="openEditModal('${acc.email}', '${acc.name}', '${acc.company || ''}')" class="btn-icon" title="Edit Account">
                                <i class="fas fa-edit"></i>
                            </button>
                            <button onclick="testAccount('${acc.email}')" class="btn-icon" title="Test Connection">
                                <i class="fas fa-plug"></i>
                            </button>
                        </div>
                        <div class="day-tag">DAY ${acc.day}</div>
                    </div>
                    <div class="progress-container">
                        <div class="progress-labels">
                            <span>Sent: ${acc.sent_today}</span>
                            <span>Limit: ${acc.limit_today}</span>
                        </div>
                        <div class="progress-bar">
                            <div class="progress-fill" style="width: ${percentage}%"></div>
                        </div>
                    </div>
                </div>
                `;
            }).join('');
        } catch (err) { console.error(err); }
    }

    // Global testing function
    window.testAccount = async (email) => {
        showToast(`Testing connection for ${email}...`, 'info');
        try {
            const resp = await fetch('/api/test-connection', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ email })
            });
            const data = await resp.json();
            if (data.success) {
                showToast(`SMTP Connection Successful for ${email}`, 'success');
            } else {
                showToast(`SMTP Connection Failed: ${data.message}`, 'error');
            }
        } catch (err) {
            showToast('Network error during SMTP test', 'error');
        }
    };

    // Modal Logic
    window.openEditModal = (email, name, company) => {
        editEmailInput.value = email;
        editNameInput.value = name;
        editCompanyInput.value = company;
        editModal.classList.remove('hidden');
    };

    closeEditModalBtn.onclick = () => editModal.classList.add('hidden');
    window.onclick = (event) => { if (event.target == editModal) editModal.classList.add('hidden'); }

    editForm.onsubmit = async (e) => {
        e.preventDefault();
        const email = editEmailInput.value;
        const name = editNameInput.value.trim();
        const company = editCompanyInput.value.trim();

        try {
            const resp = await fetch('/api/accounts/update', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ email, name, company })
            });
            const data = await resp.json();
            if (data.success) {
                showToast('Account updated successfully', 'success');
                editModal.classList.add('hidden');
                fetchAccounts();
            } else {
                showToast(data.message, 'error');
            }
        } catch (err) {
            showToast('Failed to update account', 'error');
        }
    };

    async function fetchStats() {
        try {
            const resp = await fetch('/api/stats');
            if (!resp.ok) return;
            const state = await resp.json();

            totalSentEl.innerText = state.total_messages || 0;

            const startStr = state.warmup_start_date;
            if (startStr) {
                const start = new Date(startStr);
                const now = new Date();
                const day = Math.floor((now - start) / (1000 * 60 * 60 * 24)) + 1;
                rampDayEl.innerText = `Day ${Math.max(1, day)}`;
            }

            successRateEl.innerText = state.success_rate || '--%';
        } catch (err) { console.error(err); }
    }

    async function fetchReceivers() {
        try {
            const resp = await fetch('/api/receivers');
            if (!resp.ok) return;
            const receivers = await resp.json();

            receiverCountEl.innerText = receivers.length;

            receiversList.innerHTML = receivers.map(recv => `
                <tr>
                    <td>${escapeHtml(recv.name)}</td>
                    <td>${escapeHtml(recv.email)}</td>
                    <td class="table-actions">
                        <button onclick="deleteReceiver('${recv.email}')" class="btn-icon btn-delete" title="Delete Receiver">
                            <i class="fas fa-trash-alt"></i>
                        </button>
                    </td>
                </tr>
            `).join('');
        } catch (err) { console.error(err); }
    }

    async function fetchLogs() {
        try {
            const resp = await fetch('/api/logs');
            if (!resp.ok) return;
            const logs = await resp.json();

            const isAtBottom = logViewer.scrollHeight - logViewer.scrollTop <= logViewer.clientHeight + 50;

            logViewer.innerHTML = logs.map(log => {
                let typeClass = '';
                if (log.msg.includes('✅') || log.msg.includes('SENT')) typeClass = 'success';
                if (log.msg.includes('❌') || log.msg.includes('FAILED')) typeClass = 'error';
                if (log.msg.includes('⚠️')) typeClass = 'warning';

                const timeStr = log.time.includes(' ') ? log.time.split(' ')[1] : log.time;
                
                // Parse placement tags
                let displayMsg = escapeHtml(log.msg);
                displayMsg = displayMsg.replace(/\[INBOX\]/g, '<span class="placement-tag tag-inbox">INBOX</span>');
                displayMsg = displayMsg.replace(/\[SPAM\]/g, '<span class="placement-tag tag-spam">SPAM</span>');
                displayMsg = displayMsg.replace(/\[NOT_FOUND\]/g, '<span class="placement-tag tag-not-found">NOT FOUND</span>');

                return `
                <div class="log-entry ${typeClass}">
                    <span class="log-time">[${timeStr}]</span>
                    <span class="log-msg">${displayMsg}</span>
                </div>
                `;
            }).join('');

            if (isAtBottom) {
                logViewer.scrollTop = logViewer.scrollHeight;
            }
        } catch (err) { console.error(err); }
    }

    function showToast(msg, type = 'success') {
        const toast = document.createElement('div');
        toast.className = `toast ${type}`;
        toast.innerHTML = `
            <i class="fas fa-${type === 'error' ? 'exclamation-circle' : (type === 'warning' ? 'exclamation-triangle' : 'check-circle')}"></i>
            <span>${msg}</span>
        `;
        toastContainer.appendChild(toast);
        setTimeout(() => {
            toast.style.opacity = '0';
            toast.style.transform = 'translateX(100%)';
            setTimeout(() => toast.remove(), 300);
        }, 4000);
    }

    function escapeHtml(text) {
        if (!text) return "";
        const div = document.createElement('div');
        div.textContent = text;
        return div.innerHTML;
    }

    window.deleteReceiver = async (email) => {
        if (!confirm(`Are you sure you want to remove ${email}?`)) return;
        
        try {
            const resp = await fetch('/api/receivers', {
                method: 'DELETE',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ email })
            });
            const data = await resp.json();
            if (data.success) {
                showToast('Receiver deleted', 'success');
                fetchReceivers();
            } else {
                showToast(data.message, 'error');
            }
        } catch (err) {
            showToast('Failed to delete receiver', 'error');
        }
    };
});
