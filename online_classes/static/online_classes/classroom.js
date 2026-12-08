(() => {
    "use strict";

    const element = (id) => document.getElementById("oc-" + id);
    const root = document.getElementById("online-class");
    if (!root) return;

    const teacher = root.dataset.role === "teacher";
    const canStart = root.dataset.allowed === "true" && root.dataset.configured === "true";
    const csrf = element("csrf").querySelector("[name=csrfmiddlewaretoken]").value;
    const faDigits = "۰۱۲۳۴۵۶۷۸۹";
    const arDigits = "٠١٢٣٤٥٦٧٨٩";
    const forCode = (code) => code.trim().replace(/[۰-۹٠-٩]/g, (digit) =>
        String(Math.max(faDigits.indexOf(digit), arDigits.indexOf(digit))));
    const liveKit = window.LivekitClient;

    let state = { active: root.dataset.active === "true", admitted: root.dataset.admitted === "true" };
    let room = null;
    let connection = "idle";
    let locking = false;
    let version = 0;
    let polling = false;
    let syncing = false;
    let nextSync = 0;
    let rosterSignature;
    const media = new Map();
    const busyDevices = new Set();
    const text = (id, value) => {
        const item = element(id);
        if (item && item.textContent !== value) item.textContent = value;
    };
    const hide = (id, hidden) => {
        const item = element(id);
        if (item) item.hidden = hidden;
    };
    const message = (value = "") => text("error", value);
    const surfaceError = (error) => message(error.uiMessage || "این کار انجام نشد. اتصال را بررسی کنید و دوباره تلاش کنید.");
    const userError = (value) => Object.assign(new Error(value), {uiMessage: value});

    async function api(action, data = {}) {
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 12000);
        try {
            const response = await fetch(root.dataset.api, {
                method: "POST",
                headers: {"Content-Type": "application/json", "X-CSRFToken": csrf},
                credentials: "same-origin",
                mode: "same-origin",
                cache: "no-store",
                body: JSON.stringify({action, ...data}),
                signal: controller.signal,
            });
            let result;
            try { result = await response.json(); }
            catch {
                throw userError(response.status === 403
                    ? "دسترسی تأیید نشد. صفحه را تازه کنید و دوباره تلاش کنید."
                    : "پاسخی از سرویس کلاس دریافت نشد. دوباره تلاش کنید.");
            }
            if (!response.ok || !result.ok) {
                throw userError(typeof result.error === "string" && result.error
                    ? result.error : "پاسخ سرویس کلاس معتبر نبود.");
            }
            return result;
        } finally {
            clearTimeout(timeout);
        }
    }

    function permissions(source) {
        if (teacher) return true;
        if (state[source] !== true) return false;
        const grant = room?.localParticipant.permissions;
        if (grant?.canPublish !== true) return false;
        const allowed = grant.canPublishSources;
        const expected = source === "camera" ? 1 : 2;
        return !allowed?.length || allowed.includes(expected) || allowed.includes(source);
    }

    function updateControls() {
        const connected = connection === "connected";
        hide("connect", connected || connection === "connecting" || connection === "reconnecting");
        hide("disconnect", !room);
        hide("start-audio", !connected || room?.canPlaybackAudio !== false);
        for (const [kind, label, property] of [
            ["microphone", "میکروفون", "isMicrophoneEnabled"], ["camera", "دوربین", "isCameraEnabled"],
        ]) {
            const button = element(kind);
            const on = Boolean(room?.localParticipant[property]);
            const allow = permissions(kind);
            button.disabled = !connected || busyDevices.has(kind) || (!on && !allow);
            button.setAttribute("aria-pressed", String(on));
            text(kind, label + ": " + (on ? "روشن" : "خاموش"));
        }
        if (!teacher) {
            const raised = state.hand_raised === true;
            element("hand").disabled = locking || !state.admitted;
            element("hand").setAttribute("aria-pressed", String(raised));
            text("hand", raised ? "پایین آوردن دست" : "بالا بردن دست");
            const allowed = [];
            if (state.microphone === true) allowed.push("میکروفون");
            if (state.camera === true) allowed.push("دوربین");
            text("permissions", allowed.length
                ? "دبیر اجازهٔ " + allowed.join(" و ") + " را داده است. روشن کردن دستگاه با خودتان است."
                : "میکروفون و دوربین فقط با اجازهٔ دبیر فعال می‌شوند.");
        }
    }

    function status(key, label) {
        connection = key;
        element("connection").dataset.state = key;
        text("connection", label);
        updateControls();
    }

    function makeBadge(label, css = "") {
        const badge = document.createElement("span");
        badge.className = "oc-badge " + css;
        badge.textContent = label;
        return badge;
    }

    function renderRoster(list = []) {
        const people = element("people");
        const byHand = [...list].sort((left, right) => Number(right.hand_raised) - Number(left.hand_raised));
        const signature = JSON.stringify(byHand);
        if (signature === rosterSignature) return;
        rosterSignature = signature;
        const focus = people.contains(document.activeElement) ? document.activeElement.dataset : {};
        const items = document.createDocumentFragment();
        let nextFocus;
        for (const person of byHand) {
            const row = document.createElement("li");
            row.className = "oc-participant";
            const caption = document.createElement("p");
            caption.className = "oc-row";
            const name = document.createElement("strong");
            name.textContent = person.name;
            caption.append(name);
            if (person.hand_raised) caption.append(makeBadge("دست بالا", "oc-badge-hand"));
            row.append(caption);
            const tools = document.createElement("div");
            tools.className = "oc-row";
            for (const [source, label] of [["microphone", "میکروفون"], ["camera", "دوربین"]]) {
                const button = document.createElement("button");
                button.type = "button";
                button.className = "oc-button";
                button.textContent = (person[source] ? "لغو اجازهٔ " : "اجازهٔ ") + label;
                button.setAttribute("aria-label", button.textContent + " برای " + person.name);
                button.dataset.identity = person.identity;
                button.dataset.source = source;
                button.addEventListener("click", () => {
                    if (locking) return;
                    const data = {
                        participant: person.identity, microphone: person.microphone === true, camera: person.camera === true,
                    };
                    data[source] = !data[source];
                    void mutate("moderate", data);
                });
                if (focus.identity === person.identity && focus.source === source) nextFocus = button;
                tools.append(button);
            }
            row.append(tools);
            items.append(row);
        }
        people.replaceChildren(items);
        hide("empty", Boolean(byHand.length));
        nextFocus?.focus();
    }

    function retireRoom(label = "متصل نیستید") {
        const previous = room;
        room = null;
        if (previous) void previous.disconnect().catch(() => {});
        for (const key of media.keys()) removeTrack(key);
        status("idle", label);
    }

    function apply(snapshot) {
        const previouslyActive = state.active;
        const previouslyAdmitted = state.admitted;
        state = {...state, ...snapshot};
        root.dataset.active = String(state.active);
        // Secrets used for connection must not be retained in UI state.
        delete state.token;
        delete state.livekit_url;

        if (teacher) {
            hide("session-on", !state.active);
            hide("session-off", state.active);
            hide("roster", !state.active);
            const start = element("start");
            start.disabled = locking || state.allowed === false || state.rtc_configured === false ||
                (state.allowed === undefined && !canStart);
            element("end").disabled = locking;
            if (state.active) {
                element("code").value = state.admission_code || element("code").value;
                renderRoster(state.participants || []);
            } else {
                element("code").value = "";
                element("end").closest("details").open = false;
            }
        } else {
            hide("admission", state.active && state.admitted);
            hide("waiting", state.active);
            hide("admit-form", !state.active);
        }
        const activeForViewer = state.active && state.admitted;
        hide("media", !activeForViewer);
        if (!activeForViewer && room) retireRoom();
        if (!teacher && previouslyActive && previouslyAdmitted && !activeForViewer) {
            message("جلسه پایان یافته یا دسترسی شما قطع شده است.");
        }

        enforceDevicePermissions();
        updateControls();
    }

    async function poll() {
        if (polling || locking || document.hidden) return;
        const stamp = version;
        polling = true;
        try {
            const result = await api("state");
            if (stamp === version && !locking) {
                apply(result);
                if (connection === "connected" && !teacher && Date.now() > nextSync &&
                    ["microphone", "camera"].some((source) => state[source] && !permissions(source))) {
                    void ensurePermissions(room);
                }
            }
        } catch {
            // Keep controls and connected media usable during transient polling failures.
        } finally {
            polling = false;
        }
    }

    async function mutate(action, data = {}, after = null) {
        if (locking) return;
        version++;
        locking = true;
        message();
        const submit = element("admit-form")?.querySelector("button");
        if (submit) submit.disabled = true;
        if (teacher) {
            element("start").disabled = true;
            element("end").disabled = true;
        }
        updateControls();
        let result;
        try {
            result = await api(action, data);
            apply(result);
        } catch (error) {
            surfaceError(error);
        } finally {
            locking = false;
            if (submit) submit.disabled = false;
            apply({});
            if (result && after) after(result);
            void poll();
        }
    }

    function showTrack(track, publication, person, local = false) {
        const key = publication?.trackSid || track.sid;
        if (!key || media.has(key)) return;
        if (track.kind === "audio" && local) return;
        const player = track.attach();
        const wrapper = document.createElement(track.kind === "video" ? "figure" : "div");
        wrapper.className = track.kind === "video" ? "oc-video" : "oc-remote-audio";
        wrapper.append(player);
        player.autoplay = true;
        if (track.kind === "audio") player.muted = false;
        if (track.kind === "video") {
            player.playsInline = true;
            player.muted = local;
            wrapper.dataset.share = String(publication.source === "screen_share");
            const caption = document.createElement("strong");
            caption.textContent = local ? "تصویر شما" : (person.name || "شرکت‌کننده");
            wrapper.append(caption);
        }
        element(track.kind === "video" ? "stage" : "audio").append(wrapper);
        media.set(key, {track, player, wrapper, identity: person.identity});
    }

    function removeTrack(key) {
        const item = media.get(key);
        if (!item) return;
        item.track.detach(item.player);
        item.wrapper.remove();
        media.delete(key);
    }

    function commitDeviceOff(current, source) {
        const local = current.localParticipant;
        const method = source === "camera" ? "setCameraEnabled" : "setMicrophoneEnabled";
        return local[method](false).catch(() => {});
    }

    function enforceDevicePermissions() {
        if (teacher || !room) return;
        const current = room;
        if (!permissions("camera") && current.localParticipant.isCameraEnabled) {
            void commitDeviceOff(current, "camera");
        }
        if (!permissions("microphone") && current.localParticipant.isMicrophoneEnabled) {
            void commitDeviceOff(current, "microphone");
        }
    }

    async function ensurePermissions(current) {
        if (teacher || current !== room || syncing) return;
        syncing = true;
        nextSync = Date.now() + 12000;
        try {
            const fresh = await api("sync");
            // Sync returns authoritative permissions; poll will bring all other state up to date.
            if (current === room) {
                state.microphone = fresh.microphone;
                state.camera = fresh.camera;
                enforceDevicePermissions();
                updateControls();
            }
        } catch (error) {
            if (current === room) surfaceError(error);
        } finally {
            syncing = false;
        }
    }

    function watch(current) {
        const event = liveKit.RoomEvent;
        const onlyCurrent = (func) => (...args) => {
            if (current === room) func(...args);
        };
        current.on(event.TrackSubscribed, onlyCurrent(showTrack));
        current.on(event.TrackUnsubscribed, onlyCurrent((track, publication) => removeTrack(publication?.trackSid || track.sid)));
        current.on(event.ParticipantDisconnected, onlyCurrent((person) => {
            for (const [key, item] of media) {
                if (item.identity === person.identity) removeTrack(key);
            }
        }));
        current.on(event.LocalTrackPublished, onlyCurrent((publication, person) => {
            if (publication.track && !publication.isMuted) showTrack(publication.track, publication, person, true);
            updateControls();
        }));
        current.on(event.LocalTrackUnpublished, onlyCurrent((publication) => {
            removeTrack(publication.trackSid);
            updateControls();
        }));
        current.on(event.TrackMuted, onlyCurrent((publication) => {
            if ((publication.kind || publication.track?.kind) === "video") removeTrack(publication.trackSid);
            updateControls();
        }));
        current.on(event.TrackUnmuted, onlyCurrent((publication, person) => {
            if (publication.track?.kind === "video") {
                showTrack(publication.track, publication, person, person === current.localParticipant);
            }
            updateControls();
        }));
        current.on(event.ParticipantPermissionsChanged, onlyCurrent(() => {
            enforceDevicePermissions();
            updateControls();
        }));
        current.on(event.AudioPlaybackStatusChanged, onlyCurrent(updateControls));
        current.on(event.Reconnecting, onlyCurrent(() => status("reconnecting", "در حال اتصال مجدد…")));
        current.on(event.Reconnected, onlyCurrent(() => {
            status("connected", "متصل");
            void ensurePermissions(current);
            void poll();
        }));
        current.on(event.Disconnected, onlyCurrent(() => {
            retireRoom("اتصال قطع شد");
            void poll();
        }));
    }

    async function connect() {
        if (room || connection === "connecting" || !state.active || !state.admitted) return;
        message();
        if (!liveKit?.Room) {
            message("فایل صوت و تصویر بارگذاری نشد. صفحه را تازه کنید و دوباره تلاش کنید.");
            return;
        }
        status("connecting", "در حال اتصال…");
        let current;
        try {
            const info = await api("token");
            if (!state.active || !state.admitted) {
                status("idle", "متصل نیستید");
                return;
            }
            current = new liveKit.Room({adaptiveStream: true, dynacast: true});
            room = current;
            watch(current);
            // No microphone/camera permission is requested by simply connecting.
            await current.connect(info.livekit_url, info.token);
            if (current !== room) return;
            status("connected", "متصل");
            void ensurePermissions(current);
        } catch (error) {
            if (!current || current === room) {
                retireRoom("اتصال برقرار نشد");
                surfaceError(error.uiMessage ? error : userError("اتصال صوت و تصویر برقرار نشد. اینترنت را بررسی کنید و دوباره دکمهٔ اتصال را بزنید."));
            }
        }
    }

    async function toggleDevice(source) {
        const current = room;
        if (!current || connection !== "connected" || busyDevices.has(source)) return;
        const local = current.localParticipant;
        const property = source === "camera" ? "isCameraEnabled" : "isMicrophoneEnabled";
        const method = source === "camera" ? "setCameraEnabled" : "setMicrophoneEnabled";
        const activate = !local[property];
        if (activate && !permissions(source)) return;
        busyDevices.add(source);
        updateControls();
        message();
        try {
            await local[method](activate);
            if (activate && (current !== room || !permissions(source))) await commitDeviceOff(current, source);
        } catch {
            message(source === "camera"
                ? "دوربین در دسترس نیست یا اجازهٔ آن لغو شده است. تنظیمات مرورگر را بررسی کنید."
                : "میکروفون در دسترس نیست یا اجازهٔ آن لغو شده است. تنظیمات مرورگر را بررسی کنید.");
        } finally {
            busyDevices.delete(source);
            updateControls();
        }
    }

    for (const button of root.querySelectorAll("[data-copy]")) {
        button.addEventListener("click", async () => {
            const input = document.getElementById(button.dataset.copy);
            try {
                if (!navigator.clipboard) throw new Error("unavailable");
                await navigator.clipboard.writeText(input.value);
                text("copy-status", button.dataset.copy === "oc-code" ? "کد جلسه کپی شد." : "لینک کلاس کپی شد.");
            } catch {
                input.focus();
                input.select();
                text("copy-status", "متن انتخاب شد. از گزینهٔ کپی دستگاه استفاده کنید.");
            }
        });
    }
    element("connect").addEventListener("click", connect);
    element("disconnect").addEventListener("click", () => retireRoom("اتصال را قطع کردید"));
    element("start-audio").addEventListener("click", async () => {
        try {
            await room?.startAudio();
            updateControls();
        } catch {
            message("مرورگر اجازهٔ پخش صدا نداد. تنظیمات صدای صفحه را بررسی کنید.");
        }
    });
    element("camera").addEventListener("click", () => toggleDevice("camera"));
    element("microphone").addEventListener("click", () => toggleDevice("microphone"));
    if (teacher) {
        element("start").addEventListener("click", () => mutate("start", {}, () => element("connect").focus()));
        element("end").addEventListener("click", () => mutate("end", {}, () => element("start").focus()));
    } else {
        element("admit-form").addEventListener("submit", (event) => {
            event.preventDefault();
            const form = new FormData(event.currentTarget);
            void mutate("admit", {name: form.get("name").trim(), code: forCode(form.get("code"))}, () => element("connect").focus());
        });
        element("hand").addEventListener("click", () => mutate("hand", {raised: !state.hand_raised}));
    }
    document.addEventListener("visibilitychange", () => { if (!document.hidden) void poll(); });
    apply({});
    void poll();
    setInterval(poll, teacher ? 4000 : 6000);
})();
