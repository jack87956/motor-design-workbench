const DB_NAME = "motor-design-workbench-tasks";
const DB_VERSION = 1;
const STORE_NAME = "entries";
const CHUNK_CHAR_BUDGET = 1500000; // ~1.5 MB base64 per WebSocket frame

function openDb() {
    return new Promise((resolve, reject) => {
        if (typeof indexedDB === "undefined") {
            reject(new Error("IndexedDB unavailable"));
            return;
        }
        const req = indexedDB.open(DB_NAME, DB_VERSION);
        req.onupgradeneeded = () => {
            const db = req.result;
            if (!db.objectStoreNames.contains(STORE_NAME)) {
                db.createObjectStore(STORE_NAME, {keyPath: "id"});
            }
        };
        req.onsuccess = () => resolve(req.result);
        req.onerror = () => reject(req.error || new Error("IndexedDB open failed"));
        req.onblocked = () => reject(new Error("IndexedDB open blocked"));
    });
}

async function readAllEntries() {
    const db = await openDb();
    try {
        return await new Promise((resolve, reject) => {
            const tx = db.transaction(STORE_NAME, "readonly");
            const store = tx.objectStore(STORE_NAME);
            const req = store.getAll();
            let items = [];
            req.onsuccess = () => {
                items = Array.isArray(req.result) ? req.result : [];
            };
            tx.oncomplete = () => resolve(items);
            tx.onabort = () => reject(tx.error || new Error("Read aborted"));
            tx.onerror = () => reject(tx.error || new Error("Read error"));
        });
    } finally {
        db.close();
    }
}

async function clearAllEntries() {
    const db = await openDb();
    try {
        return await new Promise((resolve, reject) => {
            const tx = db.transaction(STORE_NAME, "readwrite");
            tx.objectStore(STORE_NAME).clear();
            tx.oncomplete = () => resolve();
            tx.onabort = () => reject(tx.error || new Error("Clear aborted"));
            tx.onerror = () => reject(tx.error || new Error("Clear error"));
        });
    } finally {
        db.close();
    }
}

async function applyMutations(mutations, maxBytes) {
    const existing = await readAllEntries();
    const byId = new Map();
    for (const row of existing) {
        if (row && typeof row.id === "string") {
            byId.set(row.id, row);
        }
    }
    for (const mut of mutations) {
        if (!mut || typeof mut.id !== "string") {
            continue;
        }
        if (mut.op === "delete") {
            byId.delete(mut.id);
        } else if (mut.op === "put") {
            byId.set(mut.id, {
                id: mut.id,
                sha256: String(mut.sha256 || ""),
                zip_b64: String(mut.zip_b64 || ""),
                size_bytes: Number(mut.size_bytes || 0),
                raw_bytes: Number(mut.raw_bytes || 0),
                updated_at: Date.now(),
            });
        }
    }

    let totalBytes = 0;
    for (const row of byId.values()) {
        totalBytes += Number(row.size_bytes || (row.zip_b64 ? row.zip_b64.length : 0));
    }
    if (totalBytes > maxBytes) {
        return {
            ok: false,
            error: `本机浏览器任务缓存已达上限（50 MB），请先清理旧任务或清空本机缓存。`,
            total_bytes: existing.reduce((acc, r) => acc + Number(r.size_bytes || 0), 0),
            count: existing.length,
        };
    }

    const db = await openDb();
    try {
        await new Promise((resolve, reject) => {
            const tx = db.transaction(STORE_NAME, "readwrite");
            const store = tx.objectStore(STORE_NAME);
            for (const mut of mutations) {
                if (!mut || typeof mut.id !== "string") {
                    continue;
                }
                if (mut.op === "delete") {
                    store.delete(mut.id);
                } else if (mut.op === "put") {
                    store.put(byId.get(mut.id));
                }
            }
            tx.oncomplete = () => resolve();
            tx.onabort = () => reject(tx.error || new Error("Write aborted"));
            tx.onerror = () => reject(tx.error || new Error("Write error"));
        });
    } finally {
        db.close();
    }
    return {ok: true, total_bytes: totalBytes, count: byId.size};
}

function buildChunks(entries) {
    if (!entries.length) {
        return [[]];
    }
    const chunks = [];
    let current = [];
    let currentChars = 0;
    for (const row of entries) {
        if (!row || typeof row.id !== "string" || typeof row.zip_b64 !== "string") {
            continue;
        }
        const item = {id: row.id, sha256: row.sha256 || "", zip_b64: row.zip_b64};
        const len = item.zip_b64.length;
        if (current.length > 0 && currentChars + len > CHUNK_CHAR_BUDGET) {
            chunks.push(current);
            current = [];
            currentChars = 0;
        }
        current.push(item);
        currentChars += len;
    }
    if (current.length > 0 || !chunks.length) {
        chunks.push(current);
    }
    return chunks;
}

let state;

function nextSeq() {
    state.seq += 1;
    return state.seq;
}

async function startHydration(targetState, setStateValue) {
    if (targetState.hydrating || targetState.hydrated) {
        return;
    }
    targetState.hydrating = true;
    try {
        const entries = await readAllEntries();
        if (state !== targetState) {
            return;
        }
        const totalBytes = entries.reduce((acc, r) => acc + Number(r.size_bytes || 0), 0);
        targetState.chunks = buildChunks(entries);
        targetState.totalBytes = totalBytes;
        targetState.entryCount = entries.length;
        targetState.batchId = `${targetState.session}-${Date.now()}`;
        targetState.sentChunk = 0;
        setStateValue("sync_event", {
            kind: "hydrate_chunk",
            session: targetState.session,
            seq: nextSeq(),
            batch_id: targetState.batchId,
            chunk_index: 0,
            chunk_count: targetState.chunks.length,
            entries: targetState.chunks[0],
            total_bytes: totalBytes,
            count: entries.length,
        });
        if (targetState.chunks.length <= 1) {
            targetState.hydrated = true;
        }
    } catch {
        if (state !== targetState) {
            return;
        }
        targetState.hydrated = true;
        setStateValue("sync_event", {
            kind: "hydrate_error",
            session: targetState.session,
            seq: nextSeq(),
        });
    } finally {
        targetState.hydrating = false;
    }
}

export default function ({data, setStateValue}) {
    if (!data || !data.session) {
        return;
    }
    if (!state || state.session !== data.session) {
        state = {
            session: data.session,
            seq: 0,
            hydrating: false,
            hydrated: false,
            chunks: null,
            batchId: "",
            sentChunk: -1,
            totalBytes: 0,
            entryCount: 0,
            lastOpId: 0,
            inFlightOpId: 0,
            queuedSync: null,
            lastClearNonce: 0,
            inFlightClearNonce: 0,
        };
    }

    const current = state;

    function runSyncOp(opId, mutations, maxBytes) {
        current.inFlightOpId = opId;
        void applyMutations(mutations, maxBytes)
            .then((res) => {
                if (state !== current) return;
                current.lastOpId = opId;
                current.inFlightOpId = 0;
                current.totalBytes = res.total_bytes;
                current.entryCount = res.count;
                if (current.queuedSync && current.queuedSync.opId > current.lastOpId) {
                    const next = current.queuedSync;
                    current.queuedSync = null;
                    runSyncOp(next.opId, next.mutations, next.maxBytes);
                    return;
                }
                setStateValue("sync_event", {
                    kind: "acked",
                    session: current.session,
                    seq: nextSeq(),
                    op_id: opId,
                    ok: res.ok,
                    error: res.error || "",
                    total_bytes: res.total_bytes,
                    count: res.count,
                });
            })
            .catch(() => {
                if (state !== current) return;
                current.lastOpId = opId;
                current.inFlightOpId = 0;
                current.queuedSync = null;
                setStateValue("sync_event", {
                    kind: "acked",
                    session: current.session,
                    seq: nextSeq(),
                    op_id: opId,
                    ok: false,
                    error: "浏览器 IndexedDB 写入异常，本次任务仍保留在当前会话。",
                    total_bytes: current.totalBytes,
                    count: current.entryCount,
                });
            });
    }

    if (data.mode === "clear" && data.clear_nonce > current.lastClearNonce && data.clear_nonce !== current.inFlightClearNonce) {
        const nonce = data.clear_nonce;
        current.inFlightClearNonce = nonce;
        void clearAllEntries()
            .then(() => {
                if (state !== current) return;
                current.lastClearNonce = nonce;
                current.inFlightClearNonce = 0;
                current.totalBytes = 0;
                current.entryCount = 0;
                setStateValue("sync_event", {
                    kind: "cleared",
                    session: current.session,
                    seq: nextSeq(),
                    clear_nonce: nonce,
                    total_bytes: 0,
                    count: 0,
                });
            })
            .catch(() => {
                if (state !== current) return;
                current.inFlightClearNonce = 0;
            });
        return;
    }

    if (data.mode === "hydrate") {
        if (!current.chunks && !current.hydrating && !current.hydrated) {
            void startHydration(current, setStateValue);
            return;
        }
        if (
            current.chunks &&
            data.batch_id === current.batchId &&
            typeof data.ack_chunk === "number" &&
            data.ack_chunk === current.sentChunk &&
            current.sentChunk + 1 < current.chunks.length
        ) {
            const nextIdx = current.sentChunk + 1;
            current.sentChunk = nextIdx;
            if (nextIdx + 1 >= current.chunks.length) {
                current.hydrated = true;
            }
            setStateValue("sync_event", {
                kind: "hydrate_chunk",
                session: current.session,
                seq: nextSeq(),
                batch_id: current.batchId,
                chunk_index: nextIdx,
                chunk_count: current.chunks.length,
                entries: current.chunks[nextIdx],
                total_bytes: current.totalBytes,
                count: current.entryCount,
            });
        }
        return;
    }

    if (
        data.mode === "sync" &&
        Array.isArray(data.mutations) &&
        data.mutations.length > 0 &&
        data.op_id > current.lastOpId
    ) {
        const opId = data.op_id;
        const mutations = data.mutations;
        const maxBytes = Number(data.max_bytes || 52428800);
        if (current.inFlightOpId === 0) {
            runSyncOp(opId, mutations, maxBytes);
        } else if (opId > current.inFlightOpId) {
            current.queuedSync = {opId, mutations, maxBytes};
        }
    }
}
