import { StrictMode, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, HashRouter, Link, NavLink, Route, Routes, useLocation } from "react-router-dom";
import { useApi } from "./api";
import { Character } from "./pages/Character";
import { Characters } from "./pages/Characters";
import { Game } from "./pages/Game";
import { Fielding } from "./pages/Fielding";
import { Games } from "./pages/Games";
import { Hitting } from "./pages/Hitting";
import { Home } from "./pages/Home";
import { Pitching } from "./pages/Pitching";
import { Team } from "./pages/Team";
import { Trophies } from "./pages/Trophies";
import "./theme.css";

function Brand() {
  return (
    <Link to="/" className="brand" aria-label="Rio Stats home">
      <span className="brand-name">RIO<b>/</b>STATS</span>
    </Link>
  );
}

function DemoNotice() {
  const { data } = useApi<{ demo: boolean }>("/api/dataset");
  if (!data?.demo) return null;
  return (
    <p className="demo-notice small">
      Demo data. All games and reference statistics are simulated.
    </p>
  );
}

/** A new page starts at its top; a tab or filter change (same path) keeps your place. */
function ScrollToTop() {
  const { pathname } = useLocation();
  useEffect(() => { window.scrollTo(0, 0); }, [pathname]);
  return null;
}

/** Eight places: the team as a whole, the three ways to cut it (one row per character in
 *  each), the characters themselves, and the trophy room. On a phone the row wraps into a
 *  grid of four under the brand, so nothing is cut off; the fade at an edge only shows if
 *  a row still overflows. */
function MainNav() {
  const { pathname } = useLocation();
  const ref = useRef<HTMLElement>(null);
  const [more, setMore] = useState({ left: false, right: false });
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const update = () => setMore({
      left: el.scrollLeft > 2,
      right: el.scrollLeft + el.clientWidth < el.scrollWidth - 2,
    });
    el.querySelector<HTMLElement>("a.active")?.scrollIntoView({ block: "nearest", inline: "nearest" });
    update();
    document.fonts?.ready.then(update);  // the row's width changes once the web font is in
    el.addEventListener("scroll", update, { passive: true });
    window.addEventListener("resize", update);
    return () => { el.removeEventListener("scroll", update); window.removeEventListener("resize", update); };
  }, [pathname]);
  return (
    <nav ref={ref} className={`nav${more.left ? " more-left" : ""}${more.right ? " more-right" : ""}`} aria-label="Main">
      <NavLink to="/" end>Home</NavLink>
      <NavLink to="/games">Games</NavLink>
      <NavLink to="/team">Team</NavLink>
      <NavLink to="/hitting">Hitting</NavLink>
      <NavLink to="/pitching">Pitching</NavLink>
      <NavLink to="/fielding">Fielding</NavLink>
      <NavLink to="/characters">Characters</NavLink>
      <NavLink to="/trophies">Trophies</NavLink>
    </nav>
  );
}

function App() {
  return (
    <>
      <ScrollToTop />
      <header className="topbar">
        <div className="topbar-inner">
          <Brand />
          <MainNav />
        </div>
      </header>
      <div className="shell">
      <DemoNotice />
      <main>
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/games" element={<Games />} />
          <Route path="/games/:id" element={<Game />} />
          <Route path="/team" element={<Team />} />
          <Route path="/characters" element={<Characters />} />
          <Route path="/characters/:name" element={<Character />} />
          <Route path="/fielding" element={<Fielding />} />
          <Route path="/hitting" element={<Hitting />} />
          <Route path="/pitching" element={<Pitching />} />
          <Route path="/trophies" element={<Trophies />} />
          <Route path="*" element={<p className="empty-state">That page doesn't exist. <Link to="/">Go to the latest game</Link>.</p>} />
        </Routes>
      </main>
      </div>
    </>
  );
}

const Router = import.meta.env.MODE === "pages" ? HashRouter : BrowserRouter;

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Router>
      <App />
    </Router>
  </StrictMode>,
);
