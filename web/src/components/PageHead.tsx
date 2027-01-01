import type { ReactNode } from "react";
import { Link } from "react-router-dom";

export interface Crumb { to: string; label: ReactNode }

/** The top of every page: where you came from, what this is, and the page's controls.
 *  Long notes on method go in `about`, folded away. */
export function PageHead({ title, intro, crumbs, actions, about }: {
  title: ReactNode;
  intro?: ReactNode;
  crumbs?: Crumb[];
  actions?: ReactNode;
  about?: ReactNode;
}) {
  return (
    <header className="page-head">
      <div className="page-head-main">
        {crumbs && crumbs.length > 0 && (
          <nav className="crumbs" aria-label="Breadcrumb">
            {crumbs.map((c, i) => (
              <span key={i}><Link to={c.to}>{c.label}</Link><span className="crumb-sep" aria-hidden="true">/</span></span>
            ))}
          </nav>
        )}
        <h1>{title}</h1>
        {intro && <p className="page-intro">{intro}</p>}
        {about && (
          <details className="about">
            <summary>How these are measured</summary>
            <div className="about-body">{about}</div>
          </details>
        )}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </header>
  );
}
