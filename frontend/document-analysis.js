"use strict";
const get = id => document.getElementById(id);
const form = get("analysis-form");
const fileInput = get("file");
const operation = get("operation");
const question = get("question");
const consent = get("consent");
const status = get("status");
const result = get("result");
const answer = get("answer");
const sources = get("sources");
const controls = [fileInput, operation, question, consent, get("language"), get("analyze"), get("reset")];
let busy = false;

function setStatus(message, error = false) {
    status.textContent = message;
    status.classList.toggle("error", error);
}
function updateQuestion() {
    const show = operation.value === "question";
    get("question-section").hidden = !show;
    question.required = show;
}
operation.addEventListener("change", updateQuestion);
form.addEventListener("reset", () => {
    result.hidden = true;
    answer.replaceChildren();
    sources.replaceChildren();
    setStatus("");
    setTimeout(updateQuestion, 0);
});

// Minimal, safe formatting: never insert model output as HTML.
function appendInline(parent, text) {
    const pieces = text.split(/(\*\*[^*]+\*\*)/g);
    for (const piece of pieces) {
        if (piece.startsWith("**") && piece.endsWith("**") && piece.length > 4) {
            const bold = document.createElement("strong");
            bold.textContent = piece.slice(2, -2);
            parent.append(bold);
        } else {
            parent.append(document.createTextNode(piece));
        }
    }
}
function renderAnswer(text) {
    answer.replaceChildren();
    const lines = text.split(/\r?\n/);
    const cells = line => line.trim().replace(/^\||\|$/g, "").split("|").map(x => x.trim());
    for (let i = 0; i < lines.length; i++) {
        const line = lines[i].trim();
        if (!line) continue;
        if (line.startsWith("|") && i + 1 < lines.length &&
            /^\s*\|?\s*:?-{3,}/.test(lines[i + 1])) {
            const wrap = document.createElement("div");
            wrap.className = "table-wrap";
            const table = document.createElement("table");
            const head = document.createElement("thead");
            const body = document.createElement("tbody");
            function addRow(parent, parts, tag) {
                const tr = document.createElement("tr");
                for (const part of parts) {
                    const cell = document.createElement(tag);
                    if (tag === "th") cell.scope = "col";
                    appendInline(cell, part);
                    tr.append(cell);
                }
                parent.append(tr);
            }
            addRow(head, cells(line), "th");
            i += 2;
            while (i < lines.length && lines[i].trim().startsWith("|")) {
                addRow(body, cells(lines[i]), "td");
                i++;
            }
            i--;
            table.append(head, body);
            wrap.append(table);
            answer.append(wrap);
        } else {
            const p = document.createElement("p");
            appendInline(p, line);
            answer.append(p);
        }
    }
}

form.addEventListener("submit", async event => {
    event.preventDefault();
    if (busy) return;
    result.hidden = true;
    answer.replaceChildren();
    sources.replaceChildren();

    const file = fileInput.files[0];
    if (!file || !file.name.toLowerCase().endsWith(".pdf")) {
        setStatus("Choose a PDF file.", true);
        return;
    }
    if (file.size === 0 || file.size > 5 * 1024 * 1024) {
        setStatus("Choose a nonempty PDF no larger than 5 MB.", true);
        return;
    }
    if (!consent.checked) {
        setStatus("Consent is required.", true);
        return;
    }
    if (operation.value === "question" && !question.value.trim()) {
        setStatus("Enter a question about the document.", true);
        return;
    }

    const data = new FormData();
    data.append("file", file);
    data.append("operation", operation.value);
    data.append("question", operation.value === "question" ? question.value.trim() : "");
    data.append("consent", "true");
    data.append("language", get("language").value);

    busy = true;
    controls.forEach(control => control.disabled = true);
    get("analyze").textContent = "Analyzing...";
    setStatus("Reading the PDF and generating your analysis. Please wait...");
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 150000);
    try {
        const response = await fetch("/analyze-document", {
            method: "POST",
            body: data,
            signal: controller.signal
        });
        const payload = await response.json().catch(() => ({}));
        if (!response.ok) {
            throw new Error(typeof payload.detail === "string" ? payload.detail : "Request failed (HTTP " + response.status + ").");
        }
        if (typeof payload.answer !== "string" || !payload.answer.trim()) {
            throw new Error("The server returned no analysis.");
        }
        renderAnswer(payload.answer);
        const missing = Array.isArray(payload.missing_pages) ? payload.missing_pages : [];
        get("metadata").textContent = file.name + " | PDF pages: " + payload.total_pages +
            (missing.length ? " | Pages without readable text: " + missing.join(", ") : "");
        const refs = Array.isArray(payload.sources) ? payload.sources : [];
        for (const ref of refs) {
            if (!Number.isInteger(ref.page) || ref.page < 1) continue;
            const li = document.createElement("li");
            li.textContent = "[" + ref.page + "] PDF page " + ref.page;
            sources.append(li);
        }
        if (!sources.children.length) {
            const li = document.createElement("li");
            li.textContent = "No verified page citations returned.";
            sources.append(li);
        }
        get("disclaimer").textContent = typeof payload.disclaimer === "string" ? payload.disclaimer : "Legal information only.";
        result.hidden = false;
        setStatus("Analysis completed.");
    } catch (error) {
        setStatus(error.name === "AbortError" ? "Request timed out. The server may still be processing it; wait before trying again." : error.message || "Unable to analyze the PDF.", true);
    } finally {
        clearTimeout(timer);
        busy = false;
        controls.forEach(control => control.disabled = false);
        get("analyze").textContent = "Analyze PDF";
    }
});
updateQuestion();
