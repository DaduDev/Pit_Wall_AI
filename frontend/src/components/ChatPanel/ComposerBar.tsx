import React, { useEffect, useRef, useState } from 'react';
import { Loader2, Mic, Send, Square, Volume2, VolumeX, X, Zap } from 'lucide-react';
import { PresetPrompts } from './PresetPrompts';

export interface VoiceDraft {
  id: number;
  text: string;
}

interface ComposerBarProps {
  onSend: (text: string) => void;
  disabled?: boolean;
  isRecording?: boolean;
  isTranscribing?: boolean;
  interimTranscript?: string;
  voiceDraft?: VoiceDraft | null;
  voiceError?: string | null;
  onClearVoiceError?: () => void;
  onToggleRecording?: () => void;
  autoRadio?: boolean;
  isSpeaking?: boolean;
  onToggleAutoRadio?: () => void;
}

export function ComposerBar({
  onSend,
  disabled,
  isRecording = false,
  isTranscribing = false,
  interimTranscript = '',
  voiceDraft = null,
  voiceError = null,
  onClearVoiceError,
  onToggleRecording,
  autoRadio = false,
  isSpeaking = false,
  onToggleAutoRadio,
}: ComposerBarProps) {
  const [input, setInput] = useState('');
  const [showPrompts, setShowPrompts] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const lastDraftIdRef = useRef<number>(0);

  // Merge captured voice text into editable input box without auto-submitting
  useEffect(() => {
    if (!voiceDraft || voiceDraft.id === lastDraftIdRef.current) return;
    lastDraftIdRef.current = voiceDraft.id;
    const spoken = voiceDraft.text.trim();
    if (!spoken) return;
    setInput((prev) => {
      const existing = prev.trim();
      return existing ? `${existing} ${spoken}` : spoken;
    });
    requestAnimationFrame(() => {
      const el = textareaRef.current;
      if (el) {
        el.focus();
        const len = el.value.length;
        el.setSelectionRange(len, len);
      }
    });
  }, [voiceDraft]);

  const displayedInput =
    isRecording && interimTranscript
      ? input.trim()
        ? `${input.trim()} ${interimTranscript}`
        : interimTranscript
      : input;

  // Auto-grow textarea height smoothly up to 140px
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 140)}px`;
  }, [displayedInput]);

  // Close Quick-Prompts popover on outside click or Escape
  useEffect(() => {
    if (!showPrompts) return;
    const handleClickOutside = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setShowPrompts(false);
      }
    };
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setShowPrompts(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    window.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [showPrompts]);

  const submitQuery = () => {
    const trimmed = input.trim();
    if (!trimmed || disabled || isRecording || isTranscribing) return;
    onSend(trimmed);
    setInput('');
    setShowPrompts(false);
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    submitQuery();
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      submitQuery();
    }
  };

  const placeholderText = isTranscribing
    ? 'Transcribing speech into editable text...'
    : isRecording
      ? 'Listening... click stop when finished, then edit or press Send'
      : 'Ask PitWall AI about race results, corner telemetry, or strategy...';

  return (
    <div
      ref={containerRef}
      className="pointer-events-none fixed inset-x-0 bottom-0 z-30 bg-gradient-to-t from-[#0B0F17] via-[#0B0F17]/95 to-transparent px-4 pb-4 pt-6"
    >
      <div className="pointer-events-auto relative mx-auto w-full max-w-3xl">
        {/* Voice Feedback Banner */}
        {voiceError && (
          <div className="mb-2 flex items-center justify-between rounded-xl border border-amber-500/40 bg-[#161214]/95 px-3 py-1.5 text-xs font-mono text-[#FDE68A] shadow-lg">
            <span>{voiceError}</span>
            {onClearVoiceError && (
              <button
                type="button"
                onClick={onClearVoiceError}
                aria-label="Dismiss voice notice"
                className="ml-2 rounded p-0.5 text-[#FDE68A]/80 hover:text-white"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        )}

        {/* Compact Quick-Prompts Popover */}
        {showPrompts && (
          <div className="absolute bottom-full left-0 right-0 mb-2.5 z-40">
            <PresetPrompts
              onSelect={(prompt) => {
                onSend(prompt);
                setShowPrompts(false);
              }}
              onClose={() => setShowPrompts(false)}
              disabled={disabled}
            />
          </div>
        )}

        {/* Floating Dark Pill Composer */}
        <form
          onSubmit={handleSubmit}
          className={`flex items-end gap-2 rounded-2xl border bg-[#121824]/95 px-3 py-2 shadow-2xl backdrop-blur-md transition-colors ${
            isRecording
              ? 'border-[#E10600]/80'
              : 'border-[#1E293B] focus-within:border-[#38BDF8]/60'
          }`}
        >
          {/* Compact Quick-Prompts Toggle Button */}
          <button
            type="button"
            onClick={() => setShowPrompts((prev) => !prev)}
            disabled={disabled || isRecording}
            title="Quick engineering prompts"
            aria-expanded={showPrompts}
            className={`mb-0.5 inline-flex items-center space-x-1.5 rounded-xl border px-2.5 py-2 text-xs font-mono transition-colors shrink-0 disabled:opacity-50 ${
              showPrompts
                ? 'border-[#E10600]/60 bg-[#E10600]/15 text-white'
                : 'border-[#1E293B] bg-[#0B0F17] text-[#CBD5E1] hover:border-[#38BDF8]/50 hover:text-white'
            }`}
          >
            <Zap className="h-3.5 w-3.5 text-[#E10600]" />
            <span className="hidden sm:inline">Prompts</span>
          </button>

          {/* Auto-Growing Textarea */}
          <textarea
            ref={textareaRef}
            rows={1}
            value={displayedInput}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            disabled={disabled || isRecording || isTranscribing}
            placeholder={placeholderText}
            className="max-h-[140px] flex-1 resize-none bg-transparent py-2 text-sm text-white placeholder-[#64748B] focus:outline-none disabled:opacity-60"
          />

          {/* Pit-Wall Radio Speaker Toggle / Stop Control */}
          {onToggleAutoRadio && (
            <button
              type="button"
              onClick={onToggleAutoRadio}
              aria-label={
                isSpeaking
                  ? 'Stop Pit-Wall Radio audio'
                  : autoRadio
                    ? 'Mute Pit-Wall Voice Radio'
                    : 'Play latest reply & enable Pit-Wall Voice Radio'
              }
              aria-pressed={autoRadio || isSpeaking}
              title={
                isSpeaking
                  ? 'Speaking — click to stop audio'
                  : autoRadio
                    ? 'Pit-Wall Radio Audio: ON (click to mute)'
                    : 'Pit-Wall Radio Audio: OFF (click to read latest reply & enable radio)'
              }
              className={`mb-0.5 inline-flex items-center justify-center rounded-xl border p-2 transition-colors shrink-0 ${
                isSpeaking
                  ? 'border-emerald-400 bg-emerald-500/25 text-emerald-200 animate-pulse'
                  : autoRadio
                    ? 'border-emerald-500/50 bg-emerald-500/15 text-emerald-300 hover:bg-emerald-500/25'
                    : 'border-[#1E293B] bg-[#0B0F17] text-[#94A3B8] hover:border-[#38BDF8]/50 hover:text-white'
              }`}
            >
              {autoRadio || isSpeaking ? (
                <Volume2 className="h-4 w-4" />
              ) : (
                <VolumeX className="h-4 w-4" />
              )}
            </button>
          )}

          {/* Voice Input Mic Button */}
          <button
            type="button"
            onClick={onToggleRecording}
            disabled={disabled || isTranscribing || !onToggleRecording}
            aria-label={isRecording ? 'Stop voice capture' : 'Dictate query into input box'}
            title={
              isTranscribing
                ? 'Transcribing speech...'
                : isRecording
                  ? 'Stop recording (fills text box so you can edit)'
                  : 'Speak your query (fills text box so you can edit before sending)'
            }
            className={`mb-0.5 inline-flex items-center justify-center rounded-xl border p-2 transition-colors shrink-0 disabled:opacity-40 ${
              isRecording
                ? 'border-[#E10600] bg-[#E10600]/20 text-[#FF6B6B] animate-pulse'
                : 'border-[#1E293B] bg-[#0B0F17] text-[#CBD5E1] hover:border-[#38BDF8]/50 hover:text-white'
            }`}
          >
            {isTranscribing ? (
              <Loader2 className="h-4 w-4 animate-spin text-[#38BDF8]" />
            ) : isRecording ? (
              <Square className="h-4 w-4 fill-current" />
            ) : (
              <Mic className="h-4 w-4" />
            )}
          </button>

          {/* Send Button */}
          <button
            type="submit"
            disabled={!input.trim() || disabled || isRecording || isTranscribing}
            aria-label="Send message"
            className="mb-0.5 inline-flex items-center justify-center rounded-xl bg-[#E10600] p-2.5 text-white shadow-sm transition-colors hover:bg-[#B80500] disabled:opacity-40 shrink-0"
          >
            {disabled ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Send className="h-4 w-4" />
            )}
          </button>
        </form>
      </div>
    </div>
  );
}
