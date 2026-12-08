
const chatBox = document.getElementById("chat-box");
const questionInput = document.getElementById("question-input");
const sendButton = document.getElementById("send-button");
const chatForm = document.getElementById("chat-form");
const newChatButton = document.getElementById("new-chat");
const answerLanguage = document.getElementById("answer-language");

const welcomeHTML = chatBox.innerHTML;

let isLoading = false;
let activeRequest = null;
let chatVersion = 0;
let conversationHistory = [];
let activeChatId = null;
let savingEnabled = false;
let historyBusy = false;
const saveToggle = document.getElementById("save-chat-toggle");
const historyStatus = document.getElementById("history-status");
const chatList = document.getElementById("chat-list");

function setHistoryBusy(value) {
    historyBusy = value;
    saveToggle.disabled = value;
    newChatButton.disabled = value;
    sendButton.disabled = value || isLoading;
}

async function historyRequest(url, options = {}) {
    const response = await fetch(url, {cache: "no-store", ...options});
    if (!response.ok) throw new Error("History request failed: " + response.status);
    return response.json();
}

function displaySavedChats(chats) {
    chatList.replaceChildren();
    for (const chat of chats) {
        const row = document.createElement("div");
        row.className = "saved-chat-row";
        const open = document.createElement("button");
        open.type = "button";
        open.className = "saved-chat-link";
        open.textContent = chat.title;
        open.title = chat.title;
        open.setAttribute("aria-current", String(chat.id === activeChatId));
        open.addEventListener("click", () => openSavedChat(chat.id));
        const remove = document.createElement("button");
        remove.type = "button";
        remove.className = "saved-chat-delete";
        remove.textContent = "×";
        remove.setAttribute("aria-label", "Delete " + chat.title);
        remove.addEventListener("click", () => deleteSavedChat(chat.id));
        row.appendChild(open);
        row.appendChild(remove);
        chatList.appendChild(row);
    }
}

async function refreshSavedChats() {
    const data = await historyRequest("/chats");
    savingEnabled = data.enabled === true;
    saveToggle.checked = savingEnabled;
    const chats = Array.isArray(data.chats) ? data.chats : [];
    displaySavedChats(chats);
    historyStatus.textContent = savingEnabled
        ? (chats.length ? chats.length + " saved conversation(s)" : "No saved conversations yet")
        : "Saving is off. Existing saved chats remain available.";
    return chats;
}

async function loadSavedChat(chatId) {
    const data = await historyRequest("/chats/" + encodeURIComponent(chatId));
    resetChat();
    activeChatId = data.id;
    for (const turn of data.turns || []) {
        addMessage("user", turn.question);
        addMessage("assistant", turn.answer, false, turn.sources || []);
    }
    conversationHistory = Array.isArray(data.history) ? data.history.slice(-4) : [];
    await refreshSavedChats();
}

async function openSavedChat(chatId) {
    if (historyBusy || isLoading) return;
    setHistoryBusy(true);
    try { await loadSavedChat(chatId); }
    catch (error) { historyStatus.textContent = "Could not open saved chat."; console.error(error); }
    finally { setHistoryBusy(false); }
}

async function deleteSavedChat(chatId) {
    if (historyBusy || isLoading || !window.confirm("Delete this saved conversation?")) return;
    setHistoryBusy(true);
    try {
        await historyRequest("/chats/" + encodeURIComponent(chatId), {method: "DELETE"});
        if (activeChatId === chatId) resetChat();
        await refreshSavedChats();
    } catch (error) {
        historyStatus.textContent = "Could not delete saved chat.";
        console.error(error);
    } finally { setHistoryBusy(false); }
}

saveToggle.addEventListener("change", async () => {
    if (historyBusy || isLoading) {
        saveToggle.checked = savingEnabled;
        return;
    }
    const enabled = saveToggle.checked;
    setHistoryBusy(true);
    try {
        const result = await historyRequest("/chats/preferences", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({enabled})
        });
        savingEnabled = result.enabled === true;
        resetChat();
        await refreshSavedChats();
    } catch (error) {
        saveToggle.checked = savingEnabled;
        historyStatus.textContent = "Could not change saving preference.";
        console.error(error);
    } finally { setHistoryBusy(false); }
});


// Automatically scroll to the latest message

function scrollToBottom() {
    chatBox.scrollTop = chatBox.scrollHeight;
}


// Display user or AI messages

function addMessage(
    role,
    content,
    isError = false,
    sources = []
) {

    const welcome = document.getElementById("welcome");

    if (welcome) {
        welcome.remove();
    }

    const message = document.createElement("div");

    message.className = `message ${role}`;

    if (isError) {
        message.classList.add("error");
    }

    const avatar = document.createElement("div");

    avatar.className = "avatar";
    avatar.textContent = role === "user" ? "U" : "⚖";

    const bubble = document.createElement("div");

    bubble.className = "bubble";

    const name = document.createElement("div");

    name.className = "message-name";

    name.textContent =
        role === "user" ? "You" : "Nyaya AI";

    const messageContent = document.createElement("div");

    messageContent.className = "message-content";

    if (
        role === "assistant" &&
        !isError &&
        window.marked &&
        window.DOMPurify
    ) {
        messageContent.innerHTML =
            DOMPurify.sanitize(marked.parse(content), {
                USE_PROFILES: { html: true },
                FORBID_TAGS: ["img", "iframe", "form"]
            });
    } else {
        messageContent.textContent = content;
    }

    bubble.appendChild(name);
    bubble.appendChild(messageContent);

    if (
        role === "assistant" &&
        !isError &&
        Array.isArray(sources) &&
        sources.length > 0
    ) {
        const sourceBox = document.createElement("details");
        sourceBox.className = "legal-sources";
        sourceBox.open = true;
    
        const heading = document.createElement("summary");
        heading.textContent = "Retrieved Legal Sources";
    
        sourceBox.appendChild(heading);
    
        const grouped = new Map();
    
        for (const source of sources) {
    
            const key = `${source.filename}:${source.page}`;
    
            if (!grouped.has(key)) {
                grouped.set(key, {
                    ...source,
                    citations: []
                });
            }
    
            if (Number.isInteger(source.citation)) {
                grouped.get(key).citations.push(source.citation);
            }
        }
    
        for (const source of grouped.values()) {
    
            const link = document.createElement("a");
    
            link.className = "source-link";
    
            link.href =
                "/documents/" +
                encodeURIComponent(source.filename) +
                "#page=" +
                encodeURIComponent(source.page);
    
            link.target = "_blank";
            link.rel = "noopener noreferrer";
    
            link.textContent =
                (source.citations.length ? `[${source.citations.join(", ")}] ` : "") +
                `${source.document} - PDF Page ${source.page}`;
    
            sourceBox.appendChild(link);
        }
    
        bubble.appendChild(sourceBox);
    }

    // Copy AI response button

    if (role === "assistant" && !isError) {

        const copyButton = document.createElement("button");

        copyButton.className = "copy-button";
        copyButton.textContent = "Copy response";

        copyButton.addEventListener("click", async () => {

            try {
                await navigator.clipboard.writeText(content);

                copyButton.textContent = "Copied!";

                setTimeout(() => {
                    copyButton.textContent = "Copy response";
                }, 1500);

            } catch {
                copyButton.textContent = "Copy failed";
            }
        });

        bubble.appendChild(copyButton);
    }

    message.appendChild(avatar);
    message.appendChild(bubble);

    chatBox.appendChild(message);

    scrollToBottom();
}


// Display loading animation

function showLoading() {

    const loading = document.createElement("div");

    loading.className = "message assistant";

    loading.innerHTML = `
        <div class="avatar">⚖</div>
        <div class="bubble">
            <div class="message-name">Nyaya AI</div>
            <div class="loading">
                <span></span>
                <span></span>
                <span></span>
            </div>
            <p>Generating a response...</p>
        </div>
    `;

    chatBox.appendChild(loading);

    scrollToBottom();

    return loading;
}


// Send the user's question to FastAPI

async function sendQuestion(question) {

    question = question.trim();

    if (isLoading || historyBusy) {
        return;
    }

    if (question.length < 3 || question.length > 5000) {
        questionInput.setCustomValidity(
            "Enter a question between 3 and 5000 characters."
        );

        questionInput.reportValidity();
        return;
    }

    questionInput.setCustomValidity("");

    isLoading = true;

    const currentVersion = chatVersion;
    const controller = new AbortController();

    activeRequest = controller;

    sendButton.disabled = true;
    sendButton.textContent = "Please wait...";

    addMessage("user", question);

    questionInput.value = "";
    questionInput.style.height = "auto";

    const loading = showLoading();

    const timeout = setTimeout(() => {
        controller.abort();
    }, 150000);

    try {

        const response = await fetch("/ask", {

            method: "POST",

            headers: {
                "Content-Type": "application/json"
            },

            body: JSON.stringify({
                question: question,
                language: answerLanguage.value,
                history: conversationHistory,
                save_chat: savingEnabled,
                chat_id: savingEnabled ? activeChatId : null
            }),

            signal: controller.signal
        });

        if (!response.ok) {
            throw new Error(
                `Backend returned HTTP ${response.status}`
            );
        }

        const data = await response.json();

        if (
            typeof data.answer !== "string" ||
            !data.answer.trim()
        ) {
            throw new Error("Empty AI response");
        }

        if (currentVersion !== chatVersion) {
            return;
        }

        loading.remove();

     addMessage(
    "assistant",
    data.answer,
    false,
    data.sources || []
);

        // Keep only successful, grounded legal topics in this browser tab.
        if (Array.isArray(data.sources) && data.sources.length > 0) {
            const resolved = typeof data.resolved_question === "string"
                ? data.resolved_question : question;
            conversationHistory.push(resolved.slice(0, 5000));
            conversationHistory = conversationHistory.slice(-4);
        } else {
            // Do not carry a stale topic across an unsupported answer.
            conversationHistory = [];
        }

        if (typeof data.chat_id === "string") {
            activeChatId = data.chat_id;
            try { await refreshSavedChats(); }
            catch (error) {
                historyStatus.textContent = "Chat saved; refresh to update the list.";
                console.error(error);
            }
        }

    } catch (error) {

        if (currentVersion !== chatVersion) {
            return;
        }

        loading.remove();

        const message = error.name === "AbortError"
            ? "The request timed out. Please try again."
            : "Unable to generate a response. " +
              "Check your FastAPI server and try again.";

        addMessage("assistant", message, true);

        console.error("Request failed:", error);

    } finally {

        clearTimeout(timeout);

        if (currentVersion === chatVersion) {

            isLoading = false;
            activeRequest = null;

            sendButton.disabled = false;
            sendButton.textContent = "Send ➤";

            questionInput.focus();
        }
    }
}


// Handle form submission

chatForm.addEventListener("submit", (event) => {

    event.preventDefault();

    sendQuestion(questionInput.value);
});


// Press Enter to send a question

questionInput.addEventListener("keydown", (event) => {

    if (
        event.key === "Enter" &&
        !event.shiftKey &&
        !event.isComposing
    ) {
        event.preventDefault();

        sendQuestion(questionInput.value);
    }
});


// Automatically resize the textarea

questionInput.addEventListener("input", () => {

    questionInput.setCustomValidity("");

    questionInput.style.height = "auto";

    questionInput.style.height =
        Math.min(questionInput.scrollHeight, 150) + "px";
});


// Handle suggested questions

document.addEventListener("click", (event) => {

    const button = event.target.closest("[data-question]");

    if (button && !isLoading) {

        const question = button.dataset.question;

        sendQuestion(question);
    }
});


// Start a new chat

function resetChat() {

    chatVersion++;
    conversationHistory = [];
    activeChatId = null;

    if (activeRequest) {
        activeRequest.abort();
    }

    activeRequest = null;
    isLoading = false;

    sendButton.disabled = historyBusy;
    sendButton.textContent = "Send ➤";

    chatBox.innerHTML = welcomeHTML;

    questionInput.value = "";
    questionInput.setCustomValidity("");
    questionInput.style.height = "auto";

    questionInput.focus();
}

newChatButton.addEventListener("click", () => {
    if (!historyBusy) {
        resetChat();
        refreshSavedChats().catch(error => {
            historyStatus.textContent = "Could not refresh saved chats.";
            console.error(error);
        });
    }
});

async function initializeHistory() {
    setHistoryBusy(true);
    try {
        const chats = await refreshSavedChats();
        if (savingEnabled && chats.length) await loadSavedChat(chats[0].id);
    } catch (error) {
        savingEnabled = false;
        saveToggle.checked = false;
        historyStatus.textContent = "History unavailable. You can still ask questions privately.";
        console.error(error);
    } finally { setHistoryBusy(false); }
}

initializeHistory();
