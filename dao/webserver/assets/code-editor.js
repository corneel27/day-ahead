import * as monaco from 'monaco-editor/editor/editor.api.js'
import 'monaco-editor/features/codicon/register.js'
import 'monaco-editor/editor/contrib/folding/browser/folding.js'
import 'monaco-editor/editor/contrib/find/browser/findController.js'
import 'monaco-editor/languages/definitions/yaml/register.js'
import EditorWorker from 'monaco-editor/editor/editor.worker.js?worker'
import './code-editor.scss'

self.MonacoEnvironment = { getWorker: () => new EditorWorker() }

const theme = () => document.documentElement.getAttribute('data-bs-theme') === 'dark' ? 'vs-dark' : 'vs'
monaco.editor.setTheme(theme())
new MutationObserver(() => monaco.editor.setTheme(theme())).observe(document.documentElement, {
    attributes: true, attributeFilter: ['data-bs-theme'],
})

document.querySelectorAll('[data-code-editor]').forEach(container => {
    const textarea = container.querySelector('textarea')
    const editorElement = document.createElement('div')
    editorElement.className = 'monaco-container'
    container.append(editorElement)
    const editor = monaco.editor.create(editorElement, {
        value: textarea.value,
        language: container.dataset.language || 'plaintext',
        readOnly: textarea.readOnly,
        theme: theme(),
        automaticLayout: true,
        folding: true,
        minimap: { enabled: false },
        scrollBeyondLastLine: false,
        tabSize: 4,
    })
    const hadFocus = document.activeElement === textarea
    textarea.hidden = true
    if (hadFocus) editor.focus()
    container.addEventListener('config:focus-editor', event => {
        editor.focus()
        event.preventDefault()
    })
    editor.onDidChangeModelContent(() => {
        textarea.value = editor.getValue()
        textarea.dispatchEvent(new Event('input', { bubbles: true }))
    })
    textarea.form?.addEventListener('reset', () => {
        setTimeout(() => editor.setValue(textarea.value), 0)
    })
})
