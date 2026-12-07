"use strict";

const CONFIG = JSON.parse(document.getElementById("app-config").textContent);
const API = CONFIG.apiBase || "/api";

// ---------- small helpers ----------

const $ = (selector) => document.querySelector(selector);

const store = {
  get(key, fallback) {
    try { return JSON.parse(localStorage.getItem(`vl.${key}`)) ?? fallback; } catch { return fallback; }
  },
  set(key, value) {
    try { localStorage.setItem(`vl.${key}`, JSON.stringify(value)); } catch { /* storage unavailable */ }
  },
};

const liked = new Set(store.get("liked", []));
const saved = new Set(store.get("saved", []));
const postsById = new Map();
let nextCursor = null;

class ApiError extends Error {
  constructor(message, status) { super(message); this.status = status; }
}

async function api(path, options = {}) {
  const init = { ...options, headers: { ...(options.headers || {}) } };
  if (init.json !== undefined) {
    init.body = JSON.stringify(init.json);
    init.headers["Content-Type"] = "application/json";
    delete init.json;
  }
  const response = await fetch(`${API}${path}`, init);
  const data = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(data?.error || `Request failed (${response.status})`, response.status);
  return data;
}

function escapeHtml(value) {
  const element = document.createElement("div");
  element.textContent = value ?? "";
  return element.innerHTML;
}

// Only allow http(s) or same-origin paths into src/href attributes.
function safeUrl(value) {
  if (typeof value !== "string" || !value) return "";
  if (value.startsWith("/") && !value.startsWith("//")) return value;
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.protocol === "http:" ? url.href : "";
  } catch { return ""; }
}

let toastTimer;
function toast(message) {
  const element = $("#toast");
  element.textContent = message;
  element.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { element.hidden = true; }, 4000);
}

// ---------- rendering ----------

function postCard(post) {
  postsById.set(String(post.id), post);
  const id = String(post.id);
  return `
    <article class="post" data-post-id="${id}">
      <header class="post-header">
        <div class="post-user"><span class="post-avatar"></span>
          <div><strong>${escapeHtml(post.username)}</strong><small>${escapeHtml(post.location)}</small></div>
        </div>
      </header>
      <div class="post-actions">
        <div>
          <button class="action like-button" aria-label="Like" aria-pressed="${liked.has(id)}">${liked.has(id) ? "♥" : "♡"}</button>
        </div>
        <button class="action save-button" aria-label="Save" aria-pressed="${saved.has(id)}">${saved.has(id) ? "■" : "♧"}</button>
      </div>
      <p class="likes">${post.likes.toLocaleString()} travellers inspired</p>
      <p class="caption"><strong>${escapeHtml(post.username)}</strong> ${escapeHtml(post.caption)}</p>
    </article>`;
}

function gridCard(post) {
  postsById.set(String(post.id), post);
  const label = post.location || post.caption || post.username;
  return `<button class="grid-card" data-open-post="${post.id}" aria-label="${escapeHtml(label)}">
    <span class="grid-card-location">${escapeHtml(post.location || "Trip")}</span>
    <span class="grid-card-caption">${escapeHtml(post.caption || `Shared by ${post.username}`)}</span>
  </button>`;
}

function renderGrid(selector, posts, emptyText) {
  $(selector).innerHTML = posts.length ? posts.map(gridCard).join("") : `<div class="empty-state">${emptyText}</div>`;
}

// ---------- data loading ----------

async function loadStories() {
  const data = await api("/stories");
  $("#stories").innerHTML = data.stories.map((story) => `
    <button class="story" title="${escapeHtml(story.place)}">
      <span class="story-ring"><img src="${escapeHtml(safeUrl(story.image))}" alt="${escapeHtml(story.place)}"></span>
      <span class="story-name">${escapeHtml(story.name)}</span>
    </button>`).join("");
}

async function loadFeed({ append = false } = {}) {
  const query = append && nextCursor ? `?cursor=${nextCursor}` : "";
  const data = await api(`/posts${query}`);
  nextCursor = data.nextCursor;
  const html = data.posts.map(postCard).join("");
  if (append) $("#feed").insertAdjacentHTML("beforeend", html);
  else $("#feed").innerHTML = html || '<div class="empty-state">No posts yet. Be the first to share a trip.</div>';
  $("#load-more").hidden = !nextCursor;
  if (!append) renderGrid("#explore-grid", data.posts, "Nothing to explore yet.");
}

async function loadProfile() {
  const username = store.get("username", "");
  $("#profile-avatar").textContent = username ? username.slice(0, 2).toUpperCase() : "?";
  $("#profile-name").textContent = username || "Your profile";
  if (!username) {
    $("#profile-bio").textContent = "Share a trip to start your profile.";
    $("#profile-grid").innerHTML = "";
    return;
  }
  const data = await api(`/posts?username=${encodeURIComponent(username)}`);
  $("#profile-bio").textContent = `${data.posts.length} shared trip${data.posts.length === 1 ? "" : "s"}`;
  renderGrid("#profile-grid", data.posts, "No published posts yet.");
}

async function loadSaved() {
  const ids = [...saved];
  const posts = (await Promise.all(ids.map(async (id) => {
    if (postsById.has(id)) return postsById.get(id);
    try { return await api(`/posts/${id}`); } catch { return null; }
  }))).filter((post) => post && post.status === "published");
  renderGrid("#saved-grid", posts, "You have not saved any posts.");
}

let searchSeq = 0;
let searchTimer;
function scheduleSearch(query) {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(async () => {
    const seq = ++searchSeq;
    try {
      const data = await api(`/search?q=${encodeURIComponent(query)}`);
      if (seq !== searchSeq) return; // a newer search already started
      renderGrid("#search-results", data.posts, "No trips found.");
    } catch (error) { toast(error.message); }
  }, 250);
}

// ---------- navigation ----------

const viewLoaders = { profile: loadProfile, saved: loadSaved, search: () => scheduleSearch($("#search-input").value) };

function showView(name) {
  document.querySelectorAll(".nav-item").forEach((item) => item.classList.toggle("active", item.dataset.view === name));
  document.querySelectorAll(".view").forEach((view) => view.classList.toggle("active", view.id === `${name}-view`));
  Promise.resolve(viewLoaders[name]?.()).catch((error) => toast(error.message));
}

document.querySelectorAll(".nav-item").forEach((button) => {
  button.addEventListener("click", () => showView(button.dataset.view));
});

// ---------- interactions ----------

async function toggleLike(button) {
  const article = button.closest(".post");
  const id = article.dataset.postId;
  const wasLiked = liked.has(id);
  button.disabled = true;
  try {
    const data = await api(`/posts/${id}/like`, { method: wasLiked ? "DELETE" : "POST" });
    if (wasLiked) liked.delete(id); else liked.add(id);
    store.set("liked", [...liked]);
    button.textContent = liked.has(id) ? "♥" : "♡";
    button.setAttribute("aria-pressed", String(liked.has(id)));
    article.querySelector(".likes").textContent = `${data.likes.toLocaleString()} travellers inspired`;
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
  }
}

function toggleSave(button) {
  const id = button.closest(".post").dataset.postId;
  if (saved.has(id)) saved.delete(id); else saved.add(id);
  store.set("saved", [...saved]);
  button.textContent = saved.has(id) ? "■" : "♧";
  button.setAttribute("aria-pressed", String(saved.has(id)));
}

function openPost(id) {
  // Grid tiles jump to the post in the feed when it's loaded, else open it alone.
  const post = postsById.get(id);
  if (!post) return;
  showView("discover");
  let article = document.querySelector(`.post[data-post-id="${CSS.escape(id)}"]`);
  if (!article) {
    $("#feed").insertAdjacentHTML("afterbegin", postCard(post));
    article = document.querySelector(`.post[data-post-id="${CSS.escape(id)}"]`);
  }
  article.scrollIntoView({ behavior: "smooth", block: "start" });
}

document.addEventListener("click", (event) => {
  const like = event.target.closest(".like-button");
  if (like) return toggleLike(like);
  const save = event.target.closest(".save-button");
  if (save) return toggleSave(save);
  const tile = event.target.closest("[data-open-post]");
  if (tile) return openPost(tile.dataset.openPost);
  return undefined;
});

$("#search-input").addEventListener("input", (event) => scheduleSearch(event.target.value));
$("#load-more").addEventListener("click", () => loadFeed({ append: true }).catch((error) => toast(error.message)));

// ---------- create text post ----------

function setStatus(message, kind = "") {
  const element = $("#create-status");
  element.textContent = message;
  element.className = `form-status ${kind}`;
}

$("#create-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const username = $("#create-username").value.trim().toLowerCase();
  if (!/^[a-z0-9._]{3,30}$/.test(username)) return setStatus("Username: 3–30 characters, a–z, 0–9, dot or underscore.", "error");

  const submit = $("#create-submit");
  submit.disabled = true;
  store.set("username", username);
  try {
    setStatus("Sharing your trip…");
    await api("/posts", {
      method: "POST",
      json: { username, location: $("#create-location").value, caption: $("#create-caption").value },
    });
    setStatus("Shared!", "ok");
    $("#create-form").reset();
    $("#create-username").value = username;
    await loadFeed();
    showView("discover");
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    submit.disabled = false;
  }
  return undefined;
});

// ---------- start ----------

$("#create-username").value = store.get("username", "");
loadStories().catch((error) => toast(error.message));
loadFeed().catch((error) => toast(error.message));
