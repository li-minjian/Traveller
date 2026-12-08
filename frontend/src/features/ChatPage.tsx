import { useState } from 'react';
import { AgentBoundary } from './agent/AgentBoundary';
import { AgentChat } from './agent/AgentChat';
import { GuidedChat } from './Chat';

export type ChatMode = 'guided' | 'agentic';

/**
 * The chat with two modes: guided (question, choice, search result) and
 * agentic (a free request, the agent plans on its own).
 *
 * Guided is the default. Both stay mounted once opened, so switching keeps
 * the conversation, the typed text and a running request of either mode. The
 * agentic mode is mounted on first use and sits behind its own error
 * boundary: whatever fails there leaves the guided chat as it is.
 */
export function ChatPage() {
  const [mode, setMode] = useState<ChatMode>('guided');
  const [agentOpened, setAgentOpened] = useState(false);

  const choose = (next: ChatMode) => {
    if (next === 'agentic') setAgentOpened(true);
    setMode(next);
  };
  const modeSwitch = <ModeSwitch mode={mode} onChange={choose} />;

  return (
    <>
      <div hidden={mode !== 'guided'} data-chat-mode="guided">
        <GuidedChat modeSwitch={modeSwitch} />
      </div>
      {agentOpened && (
        <div hidden={mode !== 'agentic'} data-chat-mode="agentic">
          <AgentBoundary modeSwitch={modeSwitch}>
            <AgentChat modeSwitch={modeSwitch} />
          </AgentBoundary>
        </div>
      )}
    </>
  );
}

const MODES: { value: ChatMode; label: string; hint: string }[] = [
  { value: 'guided', label: 'Geführt', hint: 'Schritt für Schritt mit Auswahl' },
  { value: 'agentic', label: 'Agentisch', hint: 'Freie Anfrage, der Agent plant selbst' },
];

export function ModeSwitch({
  mode,
  onChange,
}: {
  mode: ChatMode;
  onChange: (mode: ChatMode) => void;
}) {
  return (
    <div
      role="radiogroup"
      aria-label="Modus"
      className="ml-2 inline-flex h-7 shrink-0 items-center rounded-full border border-line bg-mist p-0.5"
    >
      {MODES.map((item) => {
        const active = item.value === mode;
        return (
          <button
            key={item.value}
            type="button"
            role="radio"
            aria-checked={active}
            title={item.hint}
            onClick={() => onChange(item.value)}
            className={`h-6 rounded-full px-2.5 text-[10.5px] font-semibold whitespace-nowrap transition-colors ${
              active
                ? 'bg-white text-forest-deep shadow-[0_1px_2px_rgb(0_21_26/0.12)]'
                : 'text-[#4d625c] hover:text-forest-deep'
            }`}
          >
            {item.label}
          </button>
        );
      })}
    </div>
  );
}
