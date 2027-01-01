/** Static hosting transport, generated exclusively from the fictional demo API. */
type Entry = { file: string; status: number };
type Manifest = Record<string, Entry>;

export function demoKey(path: string, params: URLSearchParams): string {
  const pairs = [...params.entries()].sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0);
  return JSON.stringify([decodeURIComponent(path), pairs]);
}

type Game = { date: string | null; stadium: string; away_player: string; home_player: string };

/** The server's game list filters use inclusive calendar dates. Demo timestamps are UTC. */
export function filterDemoGames<T extends Game>(games: T[], params: URLSearchParams): T[] {
  const vs = params.get("vs"), stadium = params.get("stadium");
  const since = params.get("since"), until = params.get("until");
  return games.filter(g => {
    const day = g.date?.slice(0, 10);
    return (!vs || g.away_player === vs || g.home_player === vs)
      && (!stadium || g.stadium === stadium)
      && (!since || (!!day && day >= since))
      && (!until || (!!day && day <= until));
  });
}

let manifestPromise: Promise<Manifest> | undefined;
function manifest(): Promise<Manifest> {
  const url = new URL("demo/manifest.json", document.baseURI);
  if (!manifestPromise) {
    manifestPromise = fetch(url).then(res => {
      if (!res.ok) throw new Error("Unable to load the simulated dataset");
      return res.json() as Promise<Manifest>;
    }).catch(error => { manifestPromise = undefined; throw error; });
  }
  return manifestPromise;
}

/** Return the same JSON and HTTP status interface as the dynamic backend. */
export async function fetchDemo(path: string): Promise<Response> {
  const url = new URL(path, "http://demo.invalid");
  const isGameList = url.pathname === "/api/games";
  const entries = await manifest();
  const entry = entries[demoKey(url.pathname, isGameList ? new URLSearchParams() : url.searchParams)];
  if (!entry) return Response.json({ detail: "Not found in the simulated dataset" }, { status: 404 });
  const res = await fetch(new URL("demo/" + entry.file, document.baseURI));
  if (!res.ok) throw new Error("Unable to load the simulated response");
  const data = await res.json();
  return Response.json(isGameList && entry.status === 200 ? filterDemoGames(data, url.searchParams) : data,
    { status: entry.status });
}
