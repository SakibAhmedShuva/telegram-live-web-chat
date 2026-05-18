(function () {
    const widget = document.getElementById("chat-widget");
    const launcher = document.getElementById("chat-launcher");
    const panel = document.getElementById("chat-panel");
    const closeButton = document.getElementById("chat-close");
    const heroOpenButton = document.getElementById("open-chat-from-hero");
    const profileBox = document.getElementById("chat-profile");
    const startButton = document.getElementById("chat-start");
    const nameInput = document.getElementById("chat-name");
    const emailInput = document.getElementById("chat-email");
    const messagesBox = document.getElementById("chat-messages");
    const form = document.getElementById("chat-form");
    const messageInput = document.getElementById("chat-input");

    const pollSeconds = Number(widget.dataset.pollSeconds || 2);
    const storageKey = "telegram_live_chat_session";
    const profileKey = "telegram_live_chat_profile";

    let sessionId = localStorage.getItem(storageKey) || "";
    let lastMessageId = 0;
    let pollTimer = null;
    let sending = false;

    function loadProfile() {
        try {
            const saved = JSON.parse(localStorage.getItem(profileKey) || "{}");
            nameInput.value = saved.name || "";
            emailInput.value = saved.email || "";
        } catch (error) {
            nameInput.value = "";
            emailInput.value = "";
        }
    }

    function saveProfile() {
        localStorage.setItem(profileKey, JSON.stringify({
            name: nameInput.value.trim(),
            email: emailInput.value.trim()
        }));
    }

    function openChat() {
        panel.hidden = false;
        launcher.hidden = true;
        messageInput.focus();
        if (sessionId) {
            profileBox.hidden = true;
            startPolling();
        }
    }

    function closeChat() {
        panel.hidden = true;
        launcher.hidden = false;
    }

    function appendMessage(message) {
        const existing = messagesBox.querySelector(`[data-id="${message.id}"]`);
        if (existing) {
            return;
        }

        const bubble = document.createElement("div");
        bubble.className = `message ${message.sender}`;
        bubble.dataset.id = message.id;
        bubble.textContent = message.message;
        messagesBox.appendChild(bubble);
        const numericId = Number(message.id);
        if (Number.isFinite(numericId)) {
            lastMessageId = Math.max(lastMessageId, numericId);
        }
        messagesBox.scrollTop = messagesBox.scrollHeight;
    }

    function appendLocalSystemMessage(text) {
        appendMessage({
            id: `local-${Date.now()}`,
            sender: "system",
            message: text
        });
    }

    async function startChat() {
        saveProfile();
        startButton.disabled = true;
        startButton.textContent = "Starting...";

        try {
            const response = await fetch("/api/chat/start", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    name: nameInput.value.trim(),
                    email: emailInput.value.trim()
                })
            });

            const data = await response.json();
            if (!response.ok || !data.ok) {
                throw new Error(data.error || "Could not start chat.");
            }

            sessionId = data.session_id;
            localStorage.setItem(storageKey, sessionId);
            profileBox.hidden = true;
            await pollMessages();
            startPolling();
            messageInput.focus();
            return true;
        } catch (error) {
            appendLocalSystemMessage(error.message || "Could not start chat.");
            return false;
        } finally {
            startButton.disabled = false;
            startButton.textContent = "Start chat";
        }
    }

    async function sendMessage(text) {
        if (!text || sending) {
            return;
        }

        sending = true;
        messageInput.disabled = true;

        try {
            saveProfile();
            const response = await fetch("/api/chat/send", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    session_id: sessionId,
                    name: nameInput.value.trim(),
                    email: emailInput.value.trim(),
                    message: text
                })
            });

            const data = await response.json();
            if (!response.ok || !data.ok) {
                throw new Error(data.error || "Message failed.");
            }

            if (!sessionId) {
                sessionId = data.session_id;
                localStorage.setItem(storageKey, sessionId);
                profileBox.hidden = true;
            }

            messageInput.value = "";
            await pollMessages();
            startPolling();
        } catch (error) {
            appendLocalSystemMessage(error.message || "Message failed.");
        } finally {
            sending = false;
            messageInput.disabled = false;
            messageInput.focus();
        }
    }

    async function pollMessages() {
        if (!sessionId) {
            return;
        }

        try {
            const params = new URLSearchParams({
                session_id: sessionId,
                after_id: String(lastMessageId)
            });
            const response = await fetch(`/api/chat/messages?${params.toString()}`);
            const data = await response.json();
            if (!response.ok || !data.ok) {
                if (response.status === 404) {
                    localStorage.removeItem(storageKey);
                    sessionId = "";
                    profileBox.hidden = false;
                    appendLocalSystemMessage("Chat session expired. Start a new chat.");
                    stopPolling();
                }
                return;
            }
            data.messages.forEach(appendMessage);
        } catch (error) {
            stopPolling();
            setTimeout(startPolling, 5000);
        }
    }

    function startPolling() {
        if (pollTimer || !sessionId) {
            return;
        }
        pollTimer = setInterval(pollMessages, Math.max(1, pollSeconds) * 1000);
    }

    function stopPolling() {
        if (pollTimer) {
            clearInterval(pollTimer);
            pollTimer = null;
        }
    }

    launcher.addEventListener("click", openChat);
    closeButton.addEventListener("click", closeChat);
    if (heroOpenButton) {
        heroOpenButton.addEventListener("click", openChat);
    }

    startButton.addEventListener("click", startChat);

    form.addEventListener("submit", function (event) {
        event.preventDefault();
        const text = messageInput.value.trim();
        if (!sessionId) {
            startChat().then(function (started) {
                if (started) {
                    sendMessage(text);
                }
            });
            return;
        }
        sendMessage(text);
    });

    loadProfile();
    if (sessionId) {
        profileBox.hidden = true;
        pollMessages();
        startPolling();
    }
})();
