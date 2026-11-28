import { useEffect, useRef, useState } from 'react'
import { Button, Checkbox } from '@carbon/react'
import uPlot from 'uplot'
import 'uplot/dist/uPlot.min.css'
import type { LabelledInterval, RecordingPreview } from '../types/cloud'
import { readable } from '../utils/format'

const colors = ['#0f62fe', '#009d9a', '#8a3ffc', '#fa4d56', '#ee5396', '#198038']
const gestureColors: Record<string, string> = {
  rest: '#6f6f6f',
  fist: '#0f62fe',
  finger_spread: '#009d9a',
  wrist_flexion: '#8a3ffc',
  wrist_extension: '#fa4d56',
}

export default function RecordingChart({
  preview,
  segments,
}: {
  preview: RecordingPreview
  segments: LabelledInterval[]
}) {
  const host = useRef<HTMLDivElement>(null)
  const plot = useRef<uPlot | null>(null)
  const [hidden, setHidden] = useState<number[]>([])
  const row = preview.recording
  const duration = row.available_end_sample / row.sample_rate_hz

  useEffect(() => {
    if (!host.current || !preview.points.length) return
    const container = host.current
    const data: (number | null)[][] = Array.from({ length: row.channel_map.length + 1 }, () => [])
    let last: number | null = null
    for (const point of preview.points) {
      if (last !== null && point.sample - last > preview.stride) {
        data[0].push((last + preview.stride) / row.sample_rate_hz)
        row.channel_map.forEach((_, index) => data[index + 1].push(null))
      }
      data[0].push(point.sample / row.sample_rate_hz)
      row.channel_map.forEach((_, index) => data[index + 1].push(point.values[index]))
      last = point.sample
    }
    const chart = new uPlot(
      {
        width: container.clientWidth,
        height: 300,
        scales: { x: { time: false } },
        axes: [{ label: 'Time (seconds)' }, { label: row.units }],
        cursor: { drag: { x: true, y: false } },
        series: [
          {},
          ...row.channel_map.map((channel, index) => ({
            label: `A${channel + 1}`,
            stroke: colors[index % colors.length],
            width: 1,
            show: !hidden.includes(index),
            spanGaps: false,
          })),
        ],
      },
      data as uPlot.AlignedData,
      container,
    )
    plot.current = chart
    const observer = new ResizeObserver(() =>
      chart.setSize({ width: container.clientWidth, height: 300 }),
    )
    observer.observe(container)
    return () => {
      observer.disconnect()
      chart.destroy()
      plot.current = null
    }
  }, [preview, row, hidden])

  return (
    <section className="recording-visualization" aria-label="Signal and label visualization">
      <div className="recording-channel-controls">
        {row.channel_map.map((channel, index) => (
          <Checkbox
            key={channel}
            id={`channel-${channel}`}
            labelText={`A${channel + 1}`}
            checked={!hidden.includes(index)}
            onChange={(_, { checked }) =>
              setHidden((value) =>
                checked ? value.filter((item) => item !== index) : [...value, index],
              )
            }
          />
        ))}
        <Button
          size="sm"
          kind="ghost"
          onClick={() => plot.current?.setScale('x', { min: 0, max: duration })}
        >
          Show whole recording
        </Button>
      </div>
      <div ref={host} className="recording-chart" />
      <p className="supporting-text">
        Drag to zoom. The chart is a display projection; training uses original samples.
      </p>
      <h2>Gesture labels</h2>
      {segments.length ? (
        <>
          <div className="recording-timeline" aria-label="Gesture label timeline">
            {segments.map((segment) => (
              <button
                key={`${segment.repetition_key}-${segment.start_sample}`}
                type="button"
                style={{
                  left: `${(100 * segment.start_sample) / row.available_end_sample}%`,
                  width: `${(100 * (segment.end_sample - segment.start_sample)) / row.available_end_sample}%`,
                  background: gestureColors[segment.gesture_code] ?? '#525252',
                }}
                aria-label={`${readable(segment.gesture_code)}: ${(segment.start_sample / row.sample_rate_hz).toFixed(2)} to ${(segment.end_sample / row.sample_rate_hz).toFixed(2)} seconds`}
                onClick={() =>
                  plot.current?.setScale('x', {
                    min: segment.start_sample / row.sample_rate_hz,
                    max: segment.end_sample / row.sample_rate_hz,
                  })
                }
              />
            ))}
          </div>
          <div className="table-scroll">
            <table className="recording-labels">
              <caption>Labelled intervals</caption>
              <thead>
                <tr>
                  <th>Gesture</th>
                  <th>Start</th>
                  <th>End</th>
                  <th>Duration</th>
                </tr>
              </thead>
              <tbody>
                {segments.map((segment) => (
                  <tr key={`${segment.repetition_key}-${segment.start_sample}`}>
                    <td>{readable(segment.gesture_code)}</td>
                    <td>{(segment.start_sample / row.sample_rate_hz).toFixed(2)} s</td>
                    <td>{(segment.end_sample / row.sample_rate_hz).toFixed(2)} s</td>
                    <td>
                      {((segment.end_sample - segment.start_sample) / row.sample_rate_hz).toFixed(
                        2,
                      )}{' '}
                      s
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : (
        <p className="supporting-text">
          No gesture labels were supplied for this recording. Predictions are not ground-truth
          labels.
        </p>
      )}
    </section>
  )
}
