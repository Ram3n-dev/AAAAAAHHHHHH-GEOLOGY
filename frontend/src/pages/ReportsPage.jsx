
import { useEffect, useState } from 'react'
import { Download, Settings } from 'lucide-react'
import ModelSelect, { useModelCatalog } from '../components/ModelSelect'
import api, { apiError } from '../services/api'
import '../styles/AnalysisPage.css'
import '../styles/ReportsPage.css'

const dateFormat = new Intl.DateTimeFormat('ru-RU', {
  dateStyle: 'medium',
  timeStyle: 'short',
})

const docxUrl = (id) => `/api/reports/${encodeURIComponent(id)}/docx`

function formatReportModelName(model) {
  if (!model) return '—'

  const normalized = String(model)
    .trim()
    .toLowerCase()
    .replace(/[_-]+/g, ' ')
    .replace(/\s+/g, ' ')

  if (
    /^weights? of evidence$/.test(normalized) ||
    normalized === 'woe'
  ) {
    return 'Метод весов доказательств'
  }

  return model
}


function DownloadReport({ id }) {
  return (
    <a
      className="btn btn-secondary"
      href={docxUrl(id)}
      download
    >
      <Download size={16} />
      Скачать DOCX
    </a>
  )
}

function ProviderForm({ data, onSave }) {
  const [values, setValues] = useState(
    data.settings ?? {
      provider: data.providers[0].id,
      base_url: data.providers[0].base_url,
      model: data.providers[0].model,
    }
  )

  const [action, setAction] = useState('')
  const [result, setResult] = useState(null)

  const keySaved =
    data.has_key &&
    values.provider === data.settings?.provider &&
    values.base_url.trim().replace(/\/+$/, '') === data.settings?.base_url

  function updateField(event) {
    const { name, value } = event.target

    if (name === 'provider') {
      const provider = data.providers.find((item) => item.id === value)

      setValues(
        data.settings?.provider === value
          ? data.settings
          : {
              provider: value,
              base_url: provider.base_url,
              model: provider.model,
            }
      )

      event.target.form.elements.api_key.value = ''
    } else {
      setValues((previous) => ({
        ...previous,
        [name]: value,
      }))
    }

    setResult(null)
  }

  async function submit(event) {
    event.preventDefault()

    const form = event.currentTarget
    const keyInput = form.elements.api_key
    const check = event.nativeEvent.submitter?.value === 'check'

    setAction(check ? 'check' : 'save')
    setResult(null)

    try {
      const payload = {
        ...values,
        api_key: keyInput.value || null,
      }

      if (check) {
        const { data } = await api.post(
          '/reports/settings/check',
          payload
        )

        setResult({ message: data.message })
      } else {
        const { data } = await api.put(
          '/reports/settings',
          payload
        )

        keyInput.value = ''
        onSave(data)
        setResult({ message: 'Настройки сохранены.' })
      }
    } catch (error) {
      setResult({
        error: true,
        message: apiError(error),
      })
    } finally {
      setAction('')
    }
  }

  return (
    <form onSubmit={submit} className="geolens-panel provider-form">
      <h2>Настройка модели</h2>

      <fieldset disabled={Boolean(action)}>
        <label className="geolens-field">
          Провайдер
          <select
            className="input"
            name="provider"
            value={values.provider}
            onChange={updateField}
          >
            {data.providers.map(({ id, label }) => (
              <option key={id} value={id}>
                {label}
              </option>
            ))}
          </select>
        </label>

        <label className="geolens-field">
          Base URL
          <input
            required
            type="url"
            className="input"
            name="base_url"
            value={values.base_url}
            onChange={updateField}
          />
        </label>

        <label className="geolens-field">
          Имя модели
          <input
            required
            className="input"
            name="model"
            value={values.model}
            onChange={updateField}
          />
        </label>

        <label className="geolens-field">
          API-ключ
          <input
            type="password"
            className="input"
            name="api_key"
            autoComplete="new-password"
            placeholder={keySaved ? 'Ключ сохранён на сервере' : ''}
            onChange={() => setResult(null)}
          />
        </label>

        <div className="report-actions">
          <button
            type="submit"
            className="btn btn-primary"
            value="save"
          >
            {action === 'save' ? 'Сохранение…' : 'Сохранить'}
          </button>

          <button
            type="submit"
            className="btn btn-secondary"
            value="check"
          >
            {action === 'check'
              ? 'Проверка…'
              : 'Проверить подключение'}
          </button>
        </div>
      </fieldset>

      {result && (
        <p role={result.error ? 'alert' : 'status'}>
          {result.message}
        </p>
      )}
    </form>
  )
}

function Preview({ report }) {
  return (
    <article className="geolens-panel report-preview">
      <header className="report-heading">
        <h2>Предпросмотр</h2>
        <DownloadReport id={report.id} />
      </header>

      {report.sections.map((section) => (
        <section key={section.title}>
          <h3>{section.title}</h3>

          {section.paragraphs.map((text, index) => (
            <p key={index}>{text}</p>
          ))}

          {section.tables
            ?.filter((table) => table.rows.length)
            .map((table) => (
              <div className="report-table" key={table.title}>
                <table>
                  <caption>{table.title}</caption>

                  <thead>
                    <tr>
                      {table.columns.map((column) => (
                        <th key={column} scope="col">
                          {column}
                        </th>
                      ))}
                    </tr>
                  </thead>

                  <tbody>
                    {table.rows.map((row, rowIndex) => (
                      <tr key={rowIndex}>
                        {row.map((value, cellIndex) => (
                          <td key={cellIndex}>{value}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ))}
        </section>
      ))}
    </article>
  )
}

export default function ReportsPage() {
  const {
    models,
    selected,
    setSelected,
    error: modelError,
  } = useModelCatalog(true)

  const [settings, setSettings] = useState(null)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [settingsError, setSettingsError] = useState('')

  const [history, setHistory] = useState(null)
  const [historyError, setHistoryError] = useState('')

  const [report, setReport] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  // Меняем только отображаемые названия, не идентификаторы моделей.
  const displayModels = models?.map((model) => ({
    ...model,
    label: formatReportModelName(model.label ?? model.id),
  }))

  useEffect(() => {
    const controller = new AbortController()
    const options = { signal: controller.signal }

    api
      .get('/reports/settings', options)
      .then(({ data }) => setSettings(data))
      .catch((error) => {
        if (!controller.signal.aborted) {
          setSettingsError(apiError(error))
        }
      })

    api
      .get('/reports', options)
      .then(({ data }) => {
        setHistory((previous) => [
          ...(previous ?? []).filter(
            (entry) => !data.some((saved) => saved.id === entry.id)
          ),
          ...data,
        ])
      })
      .catch((error) => {
        if (!controller.signal.aborted) {
          setHistoryError(apiError(error))
        }
      })

    return () => controller.abort()
  }, [])

  async function generate() {
    setBusy(true)
    setError('')
    setReport(null)

    try {
      const { data } = await api.post('/reports', {
        model: selected,
      })

      setReport(data)

      const { sections, ...entry } = data

      setHistory((previous) => [
        entry,
        ...(previous ?? []),
      ])
    } catch (error) {
      setError(apiError(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="reports-page">
      <header className="page-header report-heading">
        <h1>Отчёты</h1>

        <button
          type="button"
          className="btn btn-secondary"
          aria-expanded={settingsOpen}
          disabled={!settings}
          onClick={() => setSettingsOpen(!settingsOpen)}
        >
          <Settings size={16} />
          Настройка модели
        </button>
      </header>

      {settingsError && (
        <p role="alert">{settingsError}</p>
      )}

      {settingsOpen && settings && (
        <ProviderForm
          data={settings}
          onSave={setSettings}
        />
      )}

      <section className="geolens-panel report-create">
        <h2>Сводный отчёт по Енисейскому кряжу</h2>

        <div className="report-actions">
          <ModelSelect
            models={displayModels}
            selected={selected}
            onChange={setSelected}
            disabled={busy}
          />

          <button
            type="button"
            className="btn btn-primary"
            disabled={busy || !selected || !settings}
            onClick={generate}
          >
            {busy ? 'Формирование…' : 'Сформировать отчёт'}
          </button>
        </div>

        {settings && !settings.settings && (
          <p>Перед генерацией сохраните настройки провайдера.</p>
        )}

        {busy && (
          <p role="status">
            Готовим текст и собираем документ…
          </p>
        )}

        {(modelError || error) && (
          <p role="alert">{modelError || error}</p>
        )}
      </section>

      {report && <Preview report={report} />}

      <section className="geolens-panel">
        <h2>Прошлые отчёты</h2>

        {historyError && (
          <p role="alert">{historyError}</p>
        )}

        {!history && !historyError && (
          <p role="status">Загрузка отчётов…</p>
        )}

        {history?.length === 0 && (
          <p>Сформированных отчётов пока нет.</p>
        )}

        {history?.length > 0 && (
          <div className="report-table">
            <table>
              <thead>
                <tr>
                  <th>Дата</th>
                  <th>Модель</th>
                  <th>Версия модели</th>
                  <th>Файл</th>
                </tr>
              </thead>

              <tbody>
                {history.map((item) => (
                  <tr key={item.id}>
                    <td>
                      <time dateTime={item.created_at}>
                        {dateFormat.format(
                          new Date(item.created_at)
                        )}
                      </time>
                    </td>

                    <td>{formatReportModelName(item.model)}</td>

                    <td>{item.model_version || '—'}</td>

                    <td>
                      <DownloadReport id={item.id} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}
