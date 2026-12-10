import { fetchRaw } from "./wiki.js";

const app = document.getElementById("app");
const toast = document.getElementById("toast");
let picked = new Set(JSON.parse(sessionStorage.getItem("picked") ?? "[]"));
let count = Number(sessionStorage.getItem("count") ?? 6);
let kind = "";
let stock = null;
let triedLive = false;
let loading = null;
let loadFailed = false;
let onKey = null;

// ---------- помощники ----------
function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === null || value === undefined || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "class") node.className = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

async function call(method, url, body) {
  let response;
  try {
    response = await fetch(url, { method, headers: { "Content-Type": "application/json" }, body: body && JSON.stringify(body) });
  } catch {
    throw new Error("Сервер не отвечает. Проверьте, что фабрика запущена");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Запрос не прошёл проверку");
  return data;
}

function say(text) {
  toast.textContent = text;
  clearTimeout(say.timer);
  say.timer = setTimeout(() => (toast.textContent = ""), 5000);
}

// кнопка блокируется на время запроса, ошибка показывается словами
const act = (fn) => async (event) => {
  const button = event.currentTarget;
  button.disabled = true;
  try { await fn(button); } catch (error) { say(error.message); } finally { button.disabled = false; }
};

const num = (n) => n.toLocaleString("ru-RU");
const plural = (n, one, few, many) =>
  n % 10 === 1 && n % 100 !== 11 ? one : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? few : many;
const questions = (n) => `${n} ${plural(n, "вопрос", "вопроса", "вопросов")}`;
const humanDate = (iso) => new Date(`${iso}T12:00`).toLocaleDateString("ru-RU", { day: "numeric", month: "long" });
const show = (name, value) =>
  name.startsWith("difficulty") ? `${Math.round(value * 100)} %` : `×${value.toFixed(2).replace(".", ",")}`;
const changeLine = (c) =>
  h("li", {}, `${c.label}: `, h("span", { class: "delta" }, `было ${show(c.param, c.before)}, стало ${show(c.param, c.after)}`));
const picture = (src, props) => h("img", { src, referrerpolicy: "no-referrer", ...props });

function remember() {
  sessionStorage.setItem("picked", JSON.stringify([...picked]));
  sessionStorage.setItem("count", count);
}

function dropMissing() {
  picked = new Set([...picked].filter((id) => stock.topics.some((t) => t.id === id)));
}

// ---------- темы ----------
async function home() {
  stock = await call("GET", "/api/topics");
  dropMissing();
  drawHome();
  const yesterday = new Date(Date.now() - 24 * 3600 * 1000).toISOString().slice(0, 10);
  if (!triedLive && (stock.source === "sample" || stock.date < yesterday)) refresh();
}

async function refresh() {
  triedLive = true;
  loadFailed = false;
  loading = h("progress", { max: "1", value: "0", "aria-label": "Загрузка тем" });
  document.getElementById("status")?.replaceWith(statusLine());
  try {
    const raw = await fetchRaw((share) => (loading.value = share));
    stock = await call("POST", "/api/topics", raw);
    dropMissing();
    loading = null;
    if (!location.hash.split("/")[1]) drawHome();
  } catch {
    loading = null;
    loadFailed = true;
    document.getElementById("status")?.replaceWith(statusLine());
  }
}

function statusLine() {
  const again = (text) => h("button", { class: "link", onclick: refresh }, text);
  const old = `сохранённые темы за ${humanDate(stock.date)}`;
  if (loading) return h("div", { id: "status", class: "note" }, `Загружаю свежие темы из Википедии. Пока показываю ${old}, выбирать можно уже сейчас.`, loading);
  if (loadFailed) return h("div", { id: "status", class: "note" }, `Свежие темы загрузить не вышло. Показываю ${old}. `, again("Попробовать ещё раз"));
  return h("div", { id: "status", class: "dim" }, again("Загрузить темы заново"));
}

function drawHome() {
  const visible = stock.topics.filter((t) => !kind || t.kind === kind);
  const kinds = Object.entries(stock.kinds).filter(([k]) => stock.topics.some((t) => t.kind === k));
  app.replaceChildren(h("div", { class: "home" },
    h("section", {},
      h("div", { class: "intro" },
        h("h1", {}, `Что читали ${humanDate(stock.date)}`),
        h("p", {}, `Самые популярные статьи русской Википедии за день. Из ${stock.checked} для викторины подошли ${stock.topics.length}: политику, войну, преступления и недавно умерших фабрика отсеивает.`),
        statusLine()),
      h("div", { class: "filters", role: "group", "aria-label": "Рубрика" },
        [["", "Все"], ...kinds].map(([k, name]) =>
          h("button", { "aria-pressed": String(kind === k), onclick: () => { kind = k; drawHome(); } }, name))),
      h("ul", { class: "topics" }, visible.map(topicRow))),
    orderCard()));
}

function topicRow(t) {
  const mood = t.interest > 1.05 ? "выше: вам интересно" : t.interest < 0.95 ? "ниже: вам скучно" : "просмотров";
  return h("li", {}, h("button", {
    class: "topic", "aria-pressed": String(picked.has(t.id)), "data-id": t.id, onclick: () => toggle(t.id),
  },
  t.image ? picture(t.image, { alt: "", loading: "lazy" }) : h("span", { class: "blank", "aria-hidden": "true" }, t.name[0]),
  h("span", {}, h("b", {}, t.name), h("small", {}, t.description || stock.kinds[t.kind])),
  h("span", { class: "num" }, num(t.views), h("small", {}, mood))));
}

function toggle(id) {
  if (picked.has(id)) picked.delete(id);
  else if (picked.size >= 12) return say("В одну викторину помещается 12 тем");
  else picked.add(id);
  remember();
  document.querySelectorAll(".topic").forEach((b) => b.setAttribute("aria-pressed", String(picked.has(b.dataset.id))));
  document.querySelector(".order").replaceWith(orderCard());
}

// до двух тем из каждой рубрики, начиная с верха списка, то есть с учётом интереса
function pickForMe() {
  const perKind = {};
  picked = new Set();
  for (const t of stock.topics) {
    perKind[t.kind] = (perKind[t.kind] ?? 0) + 1;
    if (perKind[t.kind] <= 2) picked.add(t.id);
    if (picked.size === 8) break;
  }
  remember();
  drawHome();
}

function orderCard() {
  const chosen = [...picked].map((id) => stock.topics.find((t) => t.id === id));
  const label = h("span", {}, questions(count));
  const missing = 3 - chosen.length;
  return h("aside", { class: "card order", "aria-label": "Новая викторина" },
    h("h2", {}, "Новая викторина"),
    chosen.length
      ? h("ul", {}, chosen.map((t) => h("li", {}, t.name,
          h("button", { "aria-label": `Убрать тему ${t.name}`, onclick: () => toggle(t.id) }, "×"))))
      : h("p", {}, "Нажмите на темы в списке, от трёх до двенадцати."),
    h("button", { class: "link", onclick: pickForMe }, "Выбрать темы за меня"),
    h("label", {}, label, h("input", {
      type: "range", min: "3", max: "12", value: count, "aria-label": "Сколько вопросов",
      oninput: (e) => { count = Number(e.target.value); label.textContent = questions(count); remember(); },
    })),
    h("button", { class: "btn", disabled: missing > 0, onclick: act(() => assemble([...picked])) },
      missing > 0 ? `Выберите ещё ${missing}` : "Собрать викторину"));
}

async function assemble(topicIds) {
  const made = await call("POST", "/api/quizzes", { topic_ids: topicIds, count });
  if (made.made < made.asked) say(`Фактов хватило только на ${questions(made.made)}`);
  location.hash = `#/quiz/${made.id}`;
}

// ---------- проверка ----------
async function check(id) {
  drawCheck(await call("GET", `/api/quizzes/${id}`));
}

function drawCheck(quiz) {
  const url = `/api/quizzes/${quiz.id}`;
  const edit = (method, path) => act(async () => drawCheck(await call(method, url + path)));
  app.replaceChildren(
    h("div", { class: "check-head" },
      h("input", {
        class: "title-input", value: quiz.title, maxlength: "80", "aria-label": "Название викторины",
        onchange: async (e) => {
          try { quiz.title = (await call("PATCH", url, { title: e.target.value.trim() })).title; say("Название сохранено"); }
          catch { e.target.value = quiz.title; say("Название не может быть пустым"); }
        },
      }),
      h("p", {}, quiz.revealed
        ? "Ответы открыты. Пройти викторину можно, но на сложность эти ответы уже не повлияют."
        : "Просмотрите вопросы и уберите лишние. Фабрика запомнит, какие типы вы выбрасываете, и станет делать их реже."),
      h("div", { class: "row" },
        h("a", { class: "btn yellow", href: `#/play/${quiz.id}` }, `Пройти ${questions(quiz.questions.length)}`),
        !quiz.revealed && h("button", { class: "btn plain", onclick: edit("POST", "/reveal") }, "Показать ответы"),
        h("button", { class: "btn plain", onclick: act(async () => {
          await navigator.clipboard.writeText(location.href.replace("#/quiz/", "#/play/"));
          say("Ссылка на прохождение скопирована");
        }) }, "Скопировать ссылку"))),
    h("div", { class: "stack" }, quiz.questions.map((q) => h("article", { class: "card check" },
      h("div", {},
        q.image && picture(q.image, { alt: "Фото к вопросу", loading: "lazy" }),
        h("h2", {}, q.prompt),
        q.text && h("p", {}, q.text),
        h("ol", {}, q.options.map((o, i) => h("li", { class: q.answer === i && "right" }, o))),
        h("small", {}, `${quiz.types[q.type]}: ${q.setup}`)),
      h("div", { class: "tools" },
        h("button", { class: "btn plain", onclick: edit("POST", `/questions/${q.id}/replace`) }, "Заменить"),
        h("button", { class: "btn plain", onclick: edit("DELETE", `/questions/${q.id}`) }, "Убрать"))))));
}

// ---------- игра ----------
async function play(quizId) {
  const game = await call("POST", `/api/quizzes/${quizId}/plays`);
  const marks = [];
  const changes = [];
  let index = 0;

  function finish() {
    sessionStorage.setItem(`changes-${game.id}`, JSON.stringify(changes));
    location.hash = `#/result/${game.id}`;
  }

  function draw() {
    const q = game.questions[index];
    const last = index === game.questions.length - 1;
    const holes = h("ul", { class: "holes", role: "img", "aria-label": `Вопрос ${index + 1} из ${game.questions.length}` },
      game.questions.map((_, i) => h("li", { class: marks[i] ?? (i === index && "now") })));
    const after = h("div", {});
    const learned = h("div", { class: "learned", "aria-live": "polite" });
    const options = q.options.map((text, i) =>
      h("button", { class: "option", onclick: () => choose(i) }, h("i", {}), h("span", {}, text), h("em", {})));

    async function choose(i) {
      if (options[0].disabled) return;
      options.forEach((o) => (o.disabled = true));
      options[i].classList.add("picked");
      let result;
      try {
        result = await call("POST", `/api/plays/${game.id}/answers`, { question_id: q.id, choice: i });
      } catch (error) {
        options.forEach((o) => (o.disabled = false));
        options[i].classList.remove("picked");
        return say(error.message);
      }
      marks[index] = result.correct ? "ok" : "bad";
      holes.children[index].className = marks[index];
      options[result.answer].classList.add("right");
      options[result.answer].lastChild.textContent = "верно";
      if (!result.correct) {
        options[i].classList.add("wrong");
        options[i].lastChild.textContent = "ваш ответ";
      }
      changes.push(...result.changes);
      learned.replaceChildren(result.changes.length
        ? h("ul", {}, result.changes.map(changeLine))
        : h("p", {}, result.skipped ?? "Сложность уже на пределе, менять нечего"));

      const react = (reaction, done) => act(async (button) => {
        const group = button.parentElement;
        const r = await call("POST", `/api/plays/${game.id}/reactions`, { question_id: q.id, reaction });
        changes.push(...r.changes);
        group.replaceChildren(h("p", {}, done));
        learned.append(h("ul", {}, r.changes.map(changeLine)));
      });
      const next = h("button", { class: "btn", onclick: () => { if (last) finish(); else { index += 1; draw(); } } },
        last ? "Посмотреть итог" : "Следующий вопрос");
      after.replaceChildren(h("div", { class: "after" },
        h("p", {}, result.explain, " ", h("a", { href: result.url, target: "_blank", rel: "noopener" }, "Статья в Википедии")),
        h("div", { class: "row" },
          h("button", { class: "btn plain", onclick: react("like", "Учтено: таких вопросов и тем будет больше.") }, "Ещё такого"),
          h("button", { class: "btn plain", onclick: react("dislike", "Учтено: таких вопросов и тем будет меньше.") }, "Скучно"),
          h("button", { class: "btn plain", onclick: react("broken", "Этот вопрос больше не появится.") }, "В вопросе ошибка")),
        h("div", {}, next)));
      next.focus({ preventScroll: true });
      next.scrollIntoView({ block: "nearest" });
    }

    app.replaceChildren(h("div", { class: "play" },
      h("article", { class: "card" }, holes,
        h("h1", {}, q.prompt),
        q.text && h("p", { class: "clue" }, q.text),
        q.image && picture(q.image, {
          class: "photo", alt: "Фото к вопросу",
          onerror: (e) => e.target.replaceWith(h("p", { class: "clue" }, "Фото не загрузилось. Ответьте наугад и нажмите «В вопросе ошибка».")),
        }),
        h("div", { class: "options" }, options),
        after),
      learned));
    onKey = (e) => { if (/^[1-4]$/.test(e.key)) choose(Number(e.key) - 1); };
    window.scrollTo(0, 0);
  }
  draw();
}

document.addEventListener("keydown", (e) => {
  if (onKey && !e.ctrlKey && !e.metaKey && !e.altKey && e.target.tagName !== "INPUT") onKey(e);
});

// ---------- итог ----------
async function result(playId) {
  const r = await call("GET", `/api/plays/${playId}`);
  // все шаги этой игры складываем в одну строку «было, стало» на параметр
  const total = new Map();
  for (const c of JSON.parse(sessionStorage.getItem(`changes-${playId}`) ?? "[]")) {
    total.set(c.param, { ...c, before: total.get(c.param)?.before ?? c.before });
  }
  const changes = [...total.values()].filter((c) => c.before !== c.after);
  app.replaceChildren(
    h("section", { class: "score" },
      h("h1", {}, `Верно ${r.score} из ${r.total}`),
      h("ul", { class: "holes", "aria-hidden": "true" }, r.rows.map((row) => h("li", { class: row.correct ? "ok" : "bad" }))),
      h("div", { class: "row" },
        h("button", { class: "btn yellow", onclick: act(() => assemble(r.topics)) }, "Собрать новую по этим темам"),
        h("a", { class: "btn plain", href: "#/" }, "Выбрать другие темы"))),
    h("h2", {}, "Что фабрика поменяла после этой игры"),
    changes.length
      ? h("ul", { class: "rows" }, changes.map(changeLine))
      : h("p", { class: "rows" }, "Ничего: эти вопросы вы уже видели или открывали ответы."),
    h("h2", {}, "Ваши ответы"),
    h("ul", { class: "rows" }, r.rows.map((row) => h("li", {},
      h("b", {}, row.prompt),
      row.correct ? `Верно: ${row.right}. ` : `Вы ответили «${row.chosen}», а верно «${row.right}». `,
      h("a", { href: row.url, target: "_blank", rel: "noopener" }, `Статья: ${row.topic}`)))));
}

// ---------- список и настройки ----------
async function quizzes() {
  const list = await call("GET", "/api/quizzes");
  const plays = (n) => n ? `пройдена ${n} ${plural(n, "раз", "раза", "раз")}` : "ещё не пройдена";
  app.replaceChildren(
    h("div", { class: "intro" }, h("h1", {}, "Викторины"),
      !list.length && h("p", {}, "Пока пусто. Выберите темы, и фабрика соберёт первую."),
      !list.length && h("div", {}, h("a", { class: "btn yellow", href: "#/" }, "Выбрать темы"))),
    list.length ? h("ul", { class: "rows quizlist" }, list.map((q) => h("li", {}, h("a", { href: `#/quiz/${q.id}` },
      h("b", {}, q.title), h("span", { class: "dim" }, `${questions(q.size)}, ${plays(q.plays)}`))))) : "");
}

async function settings() {
  drawSettings(await call("GET", "/api/settings"));
}

function drawSettings(s) {
  const changed = s.params.filter((p) => p.value !== p.initial).length;
  const row = (p, max) => h("tr", { class: p.value !== p.initial && "changed" },
    h("th", { scope: "row" }, p.label.replace(/^[^«]*«|»$/g, "")),
    h("td", { class: "bar" }, h("div", { class: "track", "aria-hidden": "true" },
      h("div", { class: "fill", style: `width:${(p.value / max) * 100}%` }),
      h("div", { class: "start", style: `left:${(p.initial / max) * 100}%` }))),
    h("td", { class: "value" }, p.value === p.initial
      ? show(p.name, p.value) : `было ${show(p.name, p.initial)}, стало ${show(p.name, p.value)}`));
  const table = (prefix, max) => h("table", { class: "params" },
    h("tbody", {}, s.params.filter((p) => p.name.startsWith(prefix)).map((p) => row(p, max))));

  app.replaceChildren(
    h("div", { class: "intro" },
      h("h1", {}, "Чему научилась фабрика"),
      h("p", {}, changed
        ? "Белая черта отмечает начальное значение, жёлтая полоса текущее. По этим числам собирается каждая следующая викторина."
        : "Пока всё на начальных значениях. Пройдите викторину, и здесь появятся изменения."),
      h("div", {}, h("button", { class: "btn yellow", disabled: !changed && !s.bans.length, onclick: act(async () => {
        if (!confirm("Вернуть начальные настройки? Журнал и список вопросов с ошибками тоже очистятся. Викторины останутся.")) return;
        drawSettings(await call("POST", "/api/settings/reset"));
        say("Настройки сброшены");
      }) }, "Сбросить настройки"))),
    h("h2", {}, "Сложность"),
    h("p", { class: "dim" }, "Верный ответ поднимает её на 3,6 пункта, ошибка опускает на 8,4. Так верных ответов держится около 70 %."),
    table("difficulty", 1),
    h("h2", {}, "Как часто встречается тип вопроса"),
    h("p", { class: "dim" }, "«Ещё такого» умножает на 1,2, «Скучно» на 0,8, убранный при проверке или ошибочный вопрос на 0,9."),
    table("type", 3),
    h("h2", {}, "Интерес к рубрикам"),
    h("p", { class: "dim" }, "Двигает темы вверх или вниз в списке. Меняется кнопками «Ещё такого» и «Скучно»."),
    table("kind", 3),
    s.bans.length ? h("section", {}, h("h2", {}, "Вопросы с ошибкой"),
      h("ul", { class: "rows" }, s.bans.map((b) => h("li", {}, `${b.topic}: «${s.types[b.type]}» больше не задаём`)))) : "",
    h("h2", {}, "Журнал"),
    s.journal.length
      ? h("ul", { class: "journal" }, s.journal.map((j) => h("li", {}, h("b", {}, j.signal), h("ul", {}, j.changes.map(changeLine)))))
      : h("p", { class: "rows" }, "Записей нет."));
}

// ---------- маршруты ----------
const routes = { "": home, quizzes, settings, quiz: check, play, result };

async function route() {
  const [, name = "", id] = location.hash.split("/");
  onKey = null;
  document.querySelectorAll("[data-nav]").forEach((a) =>
    a.dataset.nav === (name || "home") ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
  window.scrollTo(0, 0);
  try {
    await (routes[name] ?? home)(id);
    app.focus({ preventScroll: true });
  } catch (error) {
    app.replaceChildren(h("div", { class: "intro" }, h("h1", {}, "Не получилось"), h("p", {}, error.message),
      h("div", {}, h("a", { class: "btn yellow", href: "#/" }, "К темам"))));
  }
}
addEventListener("hashchange", route);
route();
