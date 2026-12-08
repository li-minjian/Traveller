import { Component } from 'react';
import type { ErrorInfo, ReactNode } from 'react';

type Props = { children: ReactNode; modeSwitch: ReactNode };
type State = { failed: boolean };

/**
 * Catches a render error of the agentic mode. The guided chat is a sibling,
 * not a child, so it keeps working; the mode switch stays usable.
 */
export class AgentBoundary extends Component<Props, State> {
  state: State = { failed: false };

  static getDerivedStateFromError(): State {
    return { failed: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Agentic mode failed', error, info.componentStack);
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="grid min-h-dvh place-items-center bg-canvas p-6 font-sans text-ink">
        <div className="grid max-w-md gap-3 rounded-lg border border-line bg-white p-5 shadow-[0_1px_2px_rgb(0_21_26/0.05)]">
          <div className="flex items-center gap-2">
            <h2 className="m-0 font-display text-[22px] font-semibold">Traveller</h2>
            {this.props.modeSwitch}
          </div>
          <p role="alert" className="m-0 text-[13px] leading-relaxed text-[#203b35]">
            Der agentische Modus ist ausgefallen. Der geführte Modus funktioniert weiter.
          </p>
          <button
            type="button"
            className="justify-self-start rounded-md border border-line px-3 py-1.5 text-[12px] font-semibold text-forest hover:bg-tint"
            onClick={() => this.setState({ failed: false })}
          >
            Erneut versuchen
          </button>
        </div>
      </div>
    );
  }
}
