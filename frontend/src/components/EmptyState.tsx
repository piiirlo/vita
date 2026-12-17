import type { ReactNode } from "react";
import { StillBars } from "./GrowLoader.tsx";

type Props = {
  /** An invitation, in plain words ("Make your first chart"). */
  title: string;
  /** One short line on what it is or what happens next. */
  children?: ReactNode;
  /** The one clear action: usually a primary button or link. */
  action?: ReactNode;
};

/** The same empty / no-results message on every page (Part 20): the logo's bars standing
 * still, an invitation and one action. */
export default function EmptyState({ title, children, action }: Props) {
  return (
    <div className="card empty">
      <StillBars />
      <div className="empty-body">
        <p className="empty-title">{title}</p>
        {children && <div className="empty-text">{children}</div>}
        {action && <div className="empty-action">{action}</div>}
      </div>
    </div>
  );
}
