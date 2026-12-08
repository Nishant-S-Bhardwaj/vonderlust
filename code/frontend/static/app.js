"use strict";

const configNode = document.getElementById("app-config");
const CONFIG = configNode ? JSON.parse(configNode.textContent) : {};
const API = String(CONFIG.apiBase || "/api").replace(/\/+$/, "");
const MEDIA_ACCEPT = "image/*,video/mp4,video/webm,video/quicktime";
const $ = (selector) => document.querySelector(selector);

const store = {
  get(key, fallback) {
    try {
      return JSON.parse(localStorage.getItem(`vl.${key}`)) ?? fallback;
    } catch {
      return fallback;
    }
  },
  set(key, value) {
    try {
      localStorage.setItem(`vl.${key}`, JSON.stringify(value));
    } catch {
      return false;
    }
    return true;
  },
};

const toIdSet = (value) => new Set(Array.isArray(value) ? value.map(String) : []);
const liked = toIdSet(store.get("liked", []));
const saved = toIdSet(store.get("saved", []));
const postsById = new Map();
const storiesByIndex = new Map();
let nextCursor = null;
let searchTimer;
let searchSequence = 0;
let toastTimer;
let storyReturnFocus = null;

class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function api(path, options = {}) {
  const init = { ...options, headers: { ...(options.headers || {}) } };
  if (init.json !== undefined) {
    init.body = JSON.stringify(init.json);
    init.headers["Content-Type"] = "application/json";
    delete init.json;
  }

  const response = await fetch(`${API}${path}`, init);
  let data = null;
  if (response.status !== 204) {
    const contentType = response.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
      data = await response.json();
    }
  }
  if (!response.ok) {
    throw new ApiError(data?.error || `Request failed (${response.status})`, response.status);
  }
  return data;
}

function escapeHtml(value) {
  const element = document.createElement("span");
  element.textContent = value == null ? "" : String(value);
  return element.innerHTML;
}

function safeUrl(value) {
  if (typeof value !== "string" || !value) return "";
  if (value.startsWith("/api/")) {
    const relativeUrl = new URL(value, "https://vonderlust.invalid");
    return relativeUrl.origin === "https://vonderlust.invalid"
      && relativeUrl.pathname.startsWith("/api/")
      ? value
      : "";
  }
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.protocol === "http:" ? url.href : "";
  } catch {
    return "";
  }
}

function icon(name) {
  return `<svg aria-hidden="true" focusable="false"><use href="#icon-${name}"></use></svg>`;
}

function avatarTone(username) {
  return [...String(username)].reduce((sum, character) => sum + character.charCodeAt(0), 0) % 5;
}

function initials(username) {
  const parts = String(username || "?").split(/[._\s-]+/).filter(Boolean);
  return (parts.length > 1 ? parts[0][0] + parts[1][0] : String(username || "?").slice(0, 2)).toUpperCase();
}

function toast(message) {
  const element = $("#toast");
  element.textContent = message;
  element.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    element.hidden = true;
  }, 4200);
}

function emptyState(title, message, retry = "") {
  return `<div class="empty-state"><strong>${escapeHtml(title)}</strong><p>${escapeHtml(message)}</p>${retry}</div>`;
}

function postMediaUrl(post) {
  const key = typeof post.mediaKey === "string" ? post.mediaKey : "";
  const relativeUrl = key
    ? `${API}/media/${key.split("/").map(encodeURIComponent).join("/")}`
    : "";
  return safeUrl(post.mediaUrl) || safeUrl(relativeUrl);
}

function postCard(post) {
  const id = String(post.id);
  const username = String(post.username || "traveller");
  const location = String(post.location || "Somewhere new");
  const caption = String(post.caption || "A little note from the road.");
  const likesCount = Number.isFinite(Number(post.likes)) ? Number(post.likes) : 0;
  const scene = Math.abs(Number(post.id) || 0) % 4;
  const isLiked = liked.has(id);
  const isSaved = saved.has(id);
  const mediaUrl = postMediaUrl(post);
  const hasImage = post.mediaType === "image";
  const hasVideo = post.mediaType === "video";
  const hasMedia = hasImage || hasVideo;
  const isOwner = Boolean(store.get("username", "") && store.get("username", "") === username);
  postsById.set(id, { ...post, username, location, caption, likes: likesCount });

  let mediaMarkup;
  if (mediaUrl && hasVideo) {
    mediaMarkup = `<video class="post-media-video" controls playsinline preload="metadata" src="${escapeHtml(mediaUrl)}"></video>`;
  } else if (mediaUrl && hasImage) {
    mediaMarkup = `<img class="post-media-image" src="${escapeHtml(mediaUrl)}" alt="Travel photo from ${escapeHtml(location)}" loading="lazy" />`;
  } else if (hasMedia) {
    mediaMarkup = '<div class="media-unavailable" role="status">This media is unavailable.</div>';
  } else {
    mediaMarkup = `
      <div class="post-art scene-${scene}" data-scene="${scene}" role="img" aria-label="Illustrated travel postcard from ${escapeHtml(location)}">
        <div class="post-art-copy">
          <span class="post-art-kicker">Vonderlust field notes</span>
          <strong>${escapeHtml(location)}</strong>
          <span class="post-art-caption">A place worth remembering</span>
        </div>
      </div>`;
  }
  const mediaTools = isOwner ? `
    <div class="post-media-tools" aria-label="Manage your post">
      <div class="post-media-tool-row">
        <input type="file" data-media-input accept="${MEDIA_ACCEPT}" hidden />
        <button class="media-management-button" type="button" data-media-action="replace">Replace media</button>
        ${post.mediaKey ? `
          <label class="media-status-control">S3 status
            <select data-media-status aria-label="S3 media status">
              <option value="published" ${post.status === "archived" ? "" : "selected"}>Published</option>
              <option value="archived" ${post.status === "archived" ? "selected" : ""}>Archived</option>
            </select>
          </label>
          <button class="media-management-button" type="button" data-media-action="tags">Update media tags</button>
        ` : ""}
        <button class="media-management-button destructive" type="button" data-media-action="delete">Delete post &amp; media</button>
      </div>
      <p class="post-media-status" role="status" aria-live="polite"></p>
    </div>` : "";

  return `
    <article class="post-card" data-post-id="${escapeHtml(id)}">
      <header class="post-header">
        <div class="post-author">
          <span class="avatar post-avatar" data-tone="${avatarTone(username)}" aria-hidden="true">${escapeHtml(initials(username))}</span>
          <div class="post-byline">
            <strong>${escapeHtml(username)}</strong>
            <span>${icon("pin")}${escapeHtml(location)}</span>
          </div>
        </div>
        <span class="more-button" aria-hidden="true">${icon("more")}</span>
      </header>
      ${mediaMarkup}
      <div class="post-body">
        <div class="post-actions">
          <div class="post-action-group">
            <button class="action-button like-button" type="button" aria-label="Like post by ${escapeHtml(username)}" aria-pressed="${isLiked}">
              ${icon("heart")}<span>Like</span>
            </button>
            <button class="action-button save-button" type="button" aria-label="${isSaved ? "Remove saved trip" : "Save trip"}" aria-pressed="${isSaved}">
              ${icon("bookmark")}<span>${isSaved ? "Saved" : "Save"}</span>
            </button>
          </div>
          <span class="feed-label">${icon("sparkle")} Trip note</span>
        </div>
        <p class="post-likes">${likesCount.toLocaleString()} travellers inspired</p>
        <p class="post-caption"><strong>${escapeHtml(username)}</strong> ${escapeHtml(caption)}</p>
        ${mediaTools}
      </div>
    </article>`;
}

function gridCard(post) {
  const id = String(post.id);
  const location = String(post.location || "A little detour");
  const caption = String(post.caption || `A travel note by ${post.username || "a traveller"}`);
  const scene = Math.abs(Number(post.id) || 0) % 4;
  postsById.set(id, post);
  return `
    <button class="grid-card" type="button" data-open-post="${escapeHtml(id)}" data-scene="${scene}"
      aria-label="Open trip note from ${escapeHtml(location)}">
      <span class="grid-card-location">${escapeHtml(location)}</span>
      <span class="grid-card-caption">${escapeHtml(caption)}</span>
    </button>`;
}

function renderGrid(selector, posts, title, message) {
  const container = $(selector);
  container.innerHTML = posts.length
    ? posts.map(gridCard).join("")
    : emptyState(title, message);
}

function renderStories(stories) {
  storiesByIndex.clear();
  if (!stories.length) {
    $("#stories").innerHTML = '<p class="story-empty">No travel circles to show just yet.</p>';
    return;
  }

  $("#stories").innerHTML = stories.map((story, index) => {
    storiesByIndex.set(index, story);
    const name = String(story.name || "Traveller");
    const place = String(story.place || "A travel note");
    const image = safeUrl(story.image);
    return `
      <button class="story" type="button" data-story-index="${index}" aria-label="Open ${escapeHtml(name)}’s story from ${escapeHtml(place)}">
        <span class="story-ring"><span class="story-image-wrap${image ? "" : " fallback"}">
          ${image ? `<img src="${escapeHtml(image)}" alt="" loading="lazy" />` : ""}
        </span></span>
        <span class="story-name">${escapeHtml(name)}</span>
      </button>`;
  }).join("");

  $("#stories").querySelectorAll("img").forEach((image) => {
    image.addEventListener("error", () => image.closest(".story-image-wrap").classList.add("fallback"), { once: true });
  });
}

async function loadStories() {
  const data = await api("/stories");
  renderStories(Array.isArray(data?.stories) ? data.stories : []);
}

async function loadFeed({ append = false } = {}) {
  const params = new URLSearchParams({ limit: "20" });
  if (append && nextCursor) params.set("cursor", nextCursor);
  const data = await api(`/posts?${params.toString()}`);
  const posts = Array.isArray(data?.posts) ? data.posts : [];
  nextCursor = data?.nextCursor || null;

  if (append) {
    if (posts.length) $("#feed").insertAdjacentHTML("beforeend", posts.map(postCard).join(""));
  } else {
    $("#feed").innerHTML = posts.length
      ? posts.map(postCard).join("")
      : emptyState("The road is wide open", "Be the first to leave a travel note.", '<button class="text-button" type="button" data-view="create">Share a trip →</button>');
    renderGrid("#explore-grid", posts, "Nothing out there yet", "Be the first to share a place.");
  }
  $("#feed").setAttribute("aria-busy", "false");
  $("#load-more").hidden = !nextCursor;
}

function updateRailProfile(username) {
  const name = username || "Your travel journal";
  $("#rail-username").textContent = username ? `@${username}` : name;
  $("#rail-avatar").textContent = username ? initials(username) : "?";
  $("#rail-avatar").dataset.tone = String(avatarTone(username || "vonderlust"));
  $(".rail-profile-copy span").textContent = username ? "Your little corner of the world" : "Make this space yours";
}

async function loadProfile() {
  const username = store.get("username", "");
  $("#profile-avatar").textContent = username ? initials(username) : "?";
  $("#profile-avatar").dataset.tone = String(avatarTone(username || "vonderlust"));
  $("#profile-name").textContent = username ? `@${username}` : "Your profile";
  updateRailProfile(username);
  if (!username) {
    $("#profile-bio").textContent = "Share a trip to start your travel journal.";
    renderGrid("#profile-grid", [], "Your journal starts here", "Share a trip and it will find a home here.");
    return;
  }

  const data = await api(`/posts?username=${encodeURIComponent(username)}`);
  const posts = Array.isArray(data?.posts) ? data.posts : [];
  $("#profile-bio").textContent = `${posts.length} shared trip${posts.length === 1 ? "" : "s"}`;
  renderGrid("#profile-grid", posts, "A fresh page", "Your published trips will appear here.");
}

async function loadSaved() {
  const ids = [...saved];
  const results = await Promise.all(ids.map(async (id) => {
    if (postsById.has(id)) return postsById.get(id);
    try {
      return await api(`/posts/${encodeURIComponent(id)}`);
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) return null;
      throw error;
    }
  }));
  const posts = results.filter((post) => post && post.status === "published");
  renderGrid("#saved-grid", posts, "Nothing tucked away yet", "Save a trip note and it will be waiting here.");
}

function scheduleSearch(query) {
  clearTimeout(searchTimer);
  const sequence = ++searchSequence;
  searchTimer = setTimeout(async () => {
    try {
      const data = await api(`/search?q=${encodeURIComponent(query)}`);
      if (sequence !== searchSequence) return;
      const posts = Array.isArray(data?.posts) ? data.posts : [];
      renderGrid("#search-results", posts, "No trip notes found", "Try another place or traveller.");
    } catch (error) {
      if (sequence !== searchSequence) return;
      $("#search-results").innerHTML = emptyState("Search is taking a breather", error.message);
    }
  }, 220);
}

const viewLoaders = {
  profile: loadProfile,
  saved: loadSaved,
  search: () => scheduleSearch($("#search-input").value.trim()),
};

function showView(name) {
  const view = document.getElementById(`${name}-view`);
  if (!view) return;
  document.querySelectorAll(".view").forEach((item) => {
    const active = item === view;
    item.classList.toggle("active", active);
    item.setAttribute("aria-hidden", String(!active));
  });
  document.querySelectorAll(".nav-item[data-view]").forEach((item) => {
    const active = item.dataset.view === name;
    item.classList.toggle("active", active);
    if (active) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  });
  Promise.resolve(viewLoaders[name]?.()).catch((error) => toast(error.message));
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function openPost(id) {
  const postId = String(id);
  const post = postsById.get(postId);
  if (!post) {
    toast("That trip note is no longer available.");
    return;
  }
  showView("discover");
  let article = [...document.querySelectorAll(".post-card")].find((item) => item.dataset.postId === postId);
  if (!article) {
    $("#feed").insertAdjacentHTML("afterbegin", postCard(post));
    article = [...document.querySelectorAll(".post-card")].find((item) => item.dataset.postId === postId);
  }
  article?.scrollIntoView({ behavior: "smooth", block: "start" });
}

function openStory(index, trigger) {
  const story = storiesByIndex.get(index);
  if (!story) return;
  storyReturnFocus = trigger;
  const image = $("#story-modal-image");
  const imageUrl = safeUrl(story.image);
  image.hidden = !imageUrl;
  image.onerror = () => { image.hidden = true; };
  if (imageUrl) image.src = imageUrl;
  else image.removeAttribute("src");
  $("#story-modal-place").textContent = story.place || "A travel note";
  $("#story-modal-title").textContent = story.place || "Somewhere lovely";
  $("#story-modal-name").textContent = `A note from ${story.name || "a fellow traveller"}`;
  $("#story-modal").hidden = false;
  document.body.classList.add("modal-open");
  $("#story-close").focus();
}

function closeStory() {
  const modal = $("#story-modal");
  if (modal.hidden) return;
  modal.hidden = true;
  document.body.classList.remove("modal-open");
  storyReturnFocus?.focus();
  storyReturnFocus = null;
}

async function toggleLike(button) {
  const article = button.closest(".post-card");
  const id = article?.dataset.postId;
  if (!id) return;
  const wasLiked = liked.has(id);
  button.disabled = true;
  try {
    const data = await api(`/posts/${encodeURIComponent(id)}/like`, { method: wasLiked ? "DELETE" : "POST" });
    if (wasLiked) liked.delete(id);
    else liked.add(id);
    store.set("liked", [...liked]);
    button.setAttribute("aria-pressed", String(liked.has(id)));
    article.querySelector(".post-likes").textContent = `${Number(data.likes).toLocaleString()} travellers inspired`;
    const post = postsById.get(id);
    if (post) post.likes = Number(data.likes);
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
  }
}

function toggleSave(button) {
  const id = button.closest(".post-card")?.dataset.postId;
  if (!id) return;
  if (saved.has(id)) saved.delete(id);
  else saved.add(id);
  store.set("saved", [...saved]);
  button.setAttribute("aria-pressed", String(saved.has(id)));
  button.setAttribute("aria-label", saved.has(id) ? "Remove saved trip" : "Save trip");
  button.querySelector("span").textContent = saved.has(id) ? "Saved" : "Save";
}

function setStatus(message, kind = "") {
  const element = $("#create-status");
  element.textContent = message;
  element.className = `form-status ${kind}`;
}

function setPostMediaStatus(article, message, kind = "") {
  const status = article.querySelector(".post-media-status");
  if (!status) return;
  status.textContent = message;
  status.className = `post-media-status ${kind}`;
}

function setPostMediaControlsDisabled(article, disabled) {
  article.querySelectorAll("[data-media-action], [data-media-status]").forEach((control) => {
    control.disabled = disabled;
  });
}

async function replacePostMedia(article, input) {
  const file = input.files?.[0];
  if (!file) return;
  const id = article.dataset.postId;
  const formData = new FormData();
  formData.append("media", file);
  setPostMediaControlsDisabled(article, true);
  setPostMediaStatus(
    article,
    file.type.startsWith("video/") ? "Uploading video to media storage…" : "Uploading image to media storage…",
  );
  try {
    await api(`/posts/${encodeURIComponent(id)}`, { method: "PUT", body: formData });
    setPostMediaStatus(article, "Media uploaded. Refreshing your trip…", "ok");
    try {
      await loadFeed();
    } catch (error) {
      toast(`Media was replaced, but the feed could not refresh: ${error.message}`);
    }
  } catch (error) {
    setPostMediaStatus(article, error.message, "error");
  } finally {
    input.value = "";
    setPostMediaControlsDisabled(article, false);
  }
}

async function updatePostMediaTags(article) {
  const id = article.dataset.postId;
  const status = article.querySelector("[data-media-status]")?.value;
  if (!status) return;
  setPostMediaControlsDisabled(article, true);
  setPostMediaStatus(article, "Updating S3 media tags…");
  try {
    await api(`/posts/${encodeURIComponent(id)}/media-tags`, {
      method: "PATCH",
      json: { status },
    });
    setPostMediaStatus(article, "S3 media tags updated.", "ok");
  } catch (error) {
    setPostMediaStatus(article, error.message, "error");
  } finally {
    setPostMediaControlsDisabled(article, false);
  }
}

async function deletePost(article) {
  const id = article.dataset.postId;
  if (!window.confirm("Delete this post and its attached S3 media? This cannot be undone.")) return;
  setPostMediaControlsDisabled(article, true);
  setPostMediaStatus(article, "Deleting post and attached media…");
  try {
    await api(`/posts/${encodeURIComponent(id)}`, { method: "DELETE" });
    postsById.delete(id);
    saved.delete(id);
    store.set("saved", [...saved]);
    article.remove();
    if (!$("#feed").querySelector(".post-card")) {
      $("#feed").innerHTML = emptyState("The road is wide open", "Be the first to leave a travel note.");
    }
    toast("Post and attached media deleted.");
  } catch (error) {
    setPostMediaStatus(article, error.message, "error");
    setPostMediaControlsDisabled(article, false);
  }
}

document.addEventListener("click", (event) => {
  const target = event.target instanceof Element ? event.target : null;
  if (!target) return;

  const retryFeed = target.closest("[data-retry-feed]");
  if (retryFeed) {
    retryFeed.disabled = true;
    $("#feed").setAttribute("aria-busy", "true");
    loadFeed().catch((error) => {
      $("#feed").setAttribute("aria-busy", "false");
      $("#feed").innerHTML = emptyState("The feed could not load", error.message, '<button class="secondary-button" type="button" data-retry-feed>Try again</button>');
    });
    return;
  }

  const home = target.closest("[data-home]");
  if (home) {
    event.preventDefault();
    showView("discover");
    return;
  }

  const viewButton = target.closest("[data-view]");
  if (viewButton) {
    showView(viewButton.dataset.view);
    return;
  }

  const destination = target.closest("[data-search]");
  if (destination) {
    $("#search-input").value = destination.dataset.search;
    showView("search");
    scheduleSearch(destination.dataset.search);
    return;
  }

  const likeButton = target.closest(".like-button");
  if (likeButton) {
    toggleLike(likeButton);
    return;
  }

  const saveButton = target.closest(".save-button");
  if (saveButton) {
    toggleSave(saveButton);
    return;
  }

  const mediaAction = target.closest("[data-media-action]");
  if (mediaAction) {
    const article = mediaAction.closest(".post-card");
    if (mediaAction.dataset.mediaAction === "replace") {
      const input = article?.querySelector("[data-media-input]");
      if (input) {
        input.value = "";
        input.click();
      }
    } else if (mediaAction.dataset.mediaAction === "tags" && article) {
      updatePostMediaTags(article);
    } else if (mediaAction.dataset.mediaAction === "delete" && article) {
      deletePost(article);
    }
    return;
  }

  const storyButton = target.closest("[data-story-index]");
  if (storyButton) {
    openStory(Number(storyButton.dataset.storyIndex), storyButton);
    return;
  }

  const postTile = target.closest("[data-open-post]");
  if (postTile) openPost(postTile.dataset.openPost);
});

document.addEventListener("change", (event) => {
  const input = event.target instanceof HTMLInputElement
    ? event.target.closest("[data-media-input]")
    : null;
  if (!input) return;
  const article = input.closest(".post-card");
  if (article) replacePostMedia(article, input);
});

$("#search-input").addEventListener("input", (event) => scheduleSearch(event.target.value.trim()));
$("#load-more").addEventListener("click", async () => {
  const button = $("#load-more");
  button.disabled = true;
  try {
    await loadFeed({ append: true });
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
  }
});

$("#story-close").addEventListener("click", closeStory);
$("#story-modal").addEventListener("click", (event) => {
  if (event.target === $("#story-modal")) closeStory();
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeStory();
});

const captionInput = $("#create-caption");
captionInput.addEventListener("input", () => {
  $("#caption-count").textContent = String(captionInput.value.length);
});

$("#create-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const username = $("#create-username").value.trim().toLowerCase();
  const location = $("#create-location").value.trim();
  const caption = captionInput.value.trim();
  if (!/^[a-z0-9._]{3,30}$/.test(username)) {
    setStatus("Use 3–30 lowercase letters, numbers, dots, or underscores for your username.", "error");
    return;
  }
  if (!location && !caption) {
    setStatus("Add a place or a few words before sharing.", "error");
    return;
  }

  const submit = $("#create-submit");
  const mediaFile = $("#create-media").files[0];
  submit.disabled = true;
  setStatus(mediaFile?.type.startsWith("video/")
    ? "Uploading video and sharing your trip…"
    : mediaFile
      ? "Uploading image and sharing your trip…"
      : "Sharing your trip…");
  try {
    const formData = new FormData();
    formData.append("username", username);
    formData.append("location", location);
    formData.append("caption", caption);
    if (mediaFile) formData.append("media", mediaFile);
    await api("/posts", {
      method: "POST",
      body: formData,
    });
    store.set("username", username);
    updateRailProfile(username);
    $("#create-form").reset();
    $("#create-username").value = username;
    $("#caption-count").textContent = "0";
    setStatus("Your trip note is out in the world.", "ok");
    showView("discover");
    try {
      await loadFeed();
    } catch (error) {
      toast(`Your trip was shared, but the feed could not refresh: ${error.message}`);
    }
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    submit.disabled = false;
  }
});

$("#create-username").value = store.get("username", "");
updateRailProfile(store.get("username", ""));
loadStories().catch((error) => {
  renderStories([]);
  toast(`Travel circles could not load: ${error.message}`);
});
loadFeed().catch((error) => {
  $("#feed").setAttribute("aria-busy", "false");
  $("#feed").innerHTML = emptyState("The feed could not load", error.message, '<button class="secondary-button" type="button" data-retry-feed>Try again</button>');
});
