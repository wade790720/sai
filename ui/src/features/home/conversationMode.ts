/**
 * How much room the conversation takes (UI-HCI-001). Presentation only:
 * changing it never touches the thread, the transcript or the model's session.
 * There is no IDLE member: idle is having no messages, which the stage derives.
 */
export type ConversationMode = 'compact' | 'expanded' | 'full'
