import type { ReactNode } from 'react'

import type { Answer } from './answer.ts'
import { AnswerView } from './AnswerView.tsx'
import { SourcePanel } from './SourcePanel.tsx'

interface Props {
  answer: Answer
  opened: number | null
  onOpen(number: number | null): void
  children?: ReactNode
}

export function AnswerPanel({ answer, opened, onOpen, children }: Readonly<Props>) {
  const source = opened === null ? undefined : answer.sources.get(opened)
  return (
    <div className="assistant-answer">
      <AnswerView answer={answer} opened={opened} onCite={onOpen}>
        {children}
      </AnswerView>
      {source === undefined || opened === null ? null : (
        <SourcePanel number={opened} source={source} onClose={() => onOpen(null)} />
      )}
    </div>
  )
}
