const RECORD = "motor-design-workbench:deepseek-key:v1";
const DB = "motor-design-workbench-credentials";
const STORE = "wrapping_keys";
const SAVED = "已在此浏览器记住 Key。";

function openDatabase() {
    return new Promise((resolve, reject) => {
        const request = indexedDB.open(DB, 1);
        request.onupgradeneeded = () => request.result.createObjectStore(STORE);
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
        request.onblocked = () => reject(new Error("Browser storage is unavailable"));
    });
}

async function wrappingKey(create) {
    const candidate = create
        ? await crypto.subtle.generateKey({name: "AES-GCM", length: 256}, false, ["encrypt", "decrypt"])
        : undefined;
    const database = await openDatabase();
    try {
        return await new Promise((resolve, reject) => {
            const transaction = database.transaction(STORE, create ? "readwrite" : "readonly");
            const store = transaction.objectStore(STORE);
            const request = store.get("deepseek");
            let key;
            request.onsuccess = () => {
                key = request.result ?? candidate;
                if (!request.result && candidate) {
                    store.put(candidate, "deepseek");
                }
            };
            transaction.oncomplete = () => resolve(key);
            transaction.onabort = () => reject(transaction.error);
        });
    } finally {
        database.close();
    }
}

async function encrypt(value) {
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const encrypted = await crypto.subtle.encrypt(
        {name: "AES-GCM", iv}, await wrappingKey(true), new TextEncoder().encode(value)
    );
    return JSON.stringify({iv: [...iv], ciphertext: [...new Uint8Array(encrypted)]});
}

async function decrypt(record) {
    const {iv, ciphertext} = JSON.parse(record);
    const clear = await crypto.subtle.decrypt(
        {name: "AES-GCM", iv: new Uint8Array(iv)},
        await wrappingKey(false), new Uint8Array(ciphertext)
    );
    return new TextDecoder().decode(clear);
}

async function hydrate(state) {
    try {
        const record = localStorage.getItem(RECORD);
        if (record) {
            const value = await decrypt(record);
            if (localStorage.getItem(RECORD) === record && value) {
                state.text = value;
                state.remember = true;
                state.message = SAVED;
            }
        } else {
            state.message = "";
        }
    } catch {
        state.message = "无法读取浏览器中的 Key，可在本次会话手动输入。";
    }
    state.ready = true;
    state.render?.();
}

async function updateStorage(state, clearedMessage = "") {
    const revision = ++state.revision;
    const value = state.text.trim();
    try {
        if (!state.remember || !value) {
            localStorage.removeItem(RECORD);
            state.message = clearedMessage;
        } else {
            const previous = localStorage.getItem(RECORD);
            state.message = "正在保存到此浏览器…";
            state.render?.();
            const record = await encrypt(value);
            if (state.revision !== revision) {
                return;
            }
            if (localStorage.getItem(RECORD) !== previous) {
                state.remember = false;
                state.message = "浏览器保存记录已变更，请重新勾选记住。";
            } else {
                localStorage.setItem(RECORD, record);
                state.message = SAVED;
            }
        }
    } catch {
        if (state.revision !== revision) {
            return;
        }
        state.remember = false;
        state.message = "浏览器存储操作失败，仍可在本次会话使用 Key。";
    }
    state.render?.();
}

let session;

export default function ({parentElement, data, setStateValue}) {
    if (session?.id !== data.session) {
        if (session) {
            session.revision += 1;
            session.render = undefined;
        }
        session = {
            id: data.session,
            text: "",
            remember: false,
            ready: false,
            message: "正在读取浏览器设置…",
            published: "",
            revision: 0,
        };
        void hydrate(session);
    }

    const state = session;
    const field = parentElement.querySelector("#visitor-key");
    const remember = parentElement.querySelector("#remember-key");
    const clear = parentElement.querySelector("#clear-key");
    const status = parentElement.querySelector('[role="status"]');

    function render() {
        field.disabled = remember.disabled = clear.disabled = !state.ready;
        if (field.value !== state.text) {
            field.value = state.text;
        }
        remember.checked = state.remember;
        status.textContent = state.message;
        const value = state.text.trim();
        if (state.ready && value !== state.published) {
            state.published = value;
            setStateValue("api_key", value);
        }
    }

    field.oninput = () => {
        state.text = field.value;
        if (state.remember) {
            void updateStorage(state);
        }
        render();
    };
    remember.onchange = () => {
        state.remember = remember.checked;
        void updateStorage(state, state.remember ? "" : "已从此浏览器清除保存的 Key。");
    };
    clear.onclick = () => {
        state.text = "";
        state.remember = false;
        void updateStorage(state, "已清除本机保存的 Key。");
    };

    state.render = render;
    render();

    return () => {
        if (state.render === render) {
            state.render = undefined;
            field.oninput = null;
            remember.onchange = null;
            clear.onclick = null;
        }
    };
}
