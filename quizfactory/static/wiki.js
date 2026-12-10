// Загрузка популярных тем прямо из браузера. Ключ не нужен, запросов около двадцати, раз в день.
const CLIENT = { headers: { "Api-User-Agent": "QuizFactoryPrototype/1.0" } };
const CANDIDATES = 240;

async function api(host, params) {
  const query = new URLSearchParams({ format: "json", formatversion: "2", origin: "*", ...params });
  const response = await fetch(`https://${host}/w/api.php?${query}`, { ...CLIENT, signal: AbortSignal.timeout(20000) });
  if (!response.ok) throw new Error(`Википедия ответила ${response.status}`);
  return response.json();
}

const chunks = (list, size) =>
  Array.from({ length: Math.ceil(list.length / size) }, (_, i) => list.slice(i * size, (i + 1) * size));

// Карточка Wikidata целиком весит мегабайты, а нужны пять свойств: что это, пол, рождение, смерть, дата выхода.
async function fetchFacts(ids) {
  const query = `SELECT ?item ?prop ?value ?precision WHERE {
    VALUES ?item { ${ids.map((id) => `wd:${id}`).join(" ")} }
    { ?item wdt:P31 ?value. BIND("P31" AS ?prop) } UNION
    { ?item wdt:P21 ?value. BIND("P21" AS ?prop) } UNION
    { VALUES (?prop ?p ?psv) { ("P569" p:P569 psv:P569) ("P570" p:P570 psv:P570) ("P577" p:P577 psv:P577) }
      ?item ?p ?s. ?s a wikibase:BestRank; ?psv ?node.
      ?node wikibase:timeValue ?value; wikibase:timePrecision ?precision. } }`;
  const response = await fetch("https://query.wikidata.org/sparql?format=json", {
    method: "POST", body: new URLSearchParams({ query }), signal: AbortSignal.timeout(30000),
  });
  if (!response.ok) throw new Error(`Wikidata ответила ${response.status}`);
  const facts = {};
  for (const row of (await response.json()).results.bindings) {
    const id = row.item.value.split("/").pop();
    const value = row.precision ? [row.value.value, Number(row.precision.value)] : row.value.value.split("/").pop();
    ((facts[id] ??= {})[row.prop.value] ??= []).push(value);
  }
  return facts;
}

// Статистика иногда опаздывает на сутки. Дату узнаём из неё самой: ищем день, где у первой статьи столько же просмотров.
async function findDate(article) {
  const data = await api("ru.wikipedia.org", { action: "query", titles: article.title, prop: "pageviews", pvipdays: "5" });
  const days = Object.entries(data.query.pages[0].pageviews ?? {});
  const match = days.reverse().find(([, count]) => count === article.count);
  if (!match) throw new Error("Не удалось определить день статистики");
  return match[0];
}

export async function fetchRaw(onProgress = () => {}) {
  const top = await api("ru.wikipedia.org", { action: "query", list: "mostviewed", pvimlimit: "500" });
  const articles = top.query.mostviewed
    .filter((a) => a.ns === 0 && a.title !== "Заглавная страница" && a.count)
    .slice(0, CANDIDATES);
  const views = Object.fromEntries(articles.map((a) => [a.title, a.count]));

  const pages = [];
  const titleChunks = chunks(articles.map((a) => a.title), 20);
  for (const [i, titles] of titleChunks.entries()) {
    const data = await api("ru.wikipedia.org", {
      action: "query", redirects: "1", titles: titles.join("|"),
      prop: "extracts|pageimages|pageprops|description",
      exintro: "1", explaintext: "1", exlimit: "20", piprop: "thumbnail", pithumbsize: "480", pilimit: "20",
    });
    for (const r of data.query.redirects ?? []) views[r.to] ??= views[r.from];
    pages.push(...data.query.pages.filter((p) => p.pageprops?.wikibase_item));
    onProgress((i + 1) / (titleChunks.length + 1));
  }

  const facts = await fetchFacts([...new Set(pages.map((p) => p.pageprops.wikibase_item))]);
  onProgress(1);

  return { date: await findDate(articles[0]), views, pages, facts };
}
