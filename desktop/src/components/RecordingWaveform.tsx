import { useEffect, useRef, useState } from 'react'
import { Checkbox } from '@carbon/react'
import uPlot from 'uplot'
import 'uplot/dist/uPlot.min.css'
import type { Recording } from '../types'

type Segment = {
  gesture: string
  start_sample: number
  end_sample: number
  repetition?: string | number
  role?: string
}
export type RecordingDetail = {
  recording: Recording
  signal: { samples: number[][]; channel_map: number[]; sample_rate_hz: number }
  segments: Segment[]
  downsample_step: number
}
const colors = ['#0f62fe', '#009d9a', '#8a3ffc', '#da1e28', '#b28600', '#198038']

export default function RecordingWaveform({ detail }: { detail: RecordingDetail }) {
  const host = useRef<HTMLDivElement>(null)
  const plot = useRef<uPlot | null>(null)
  const [visible, setVisible] = useState(() => detail.signal.channel_map.map(() => true))
  useEffect(() => {
    if (!host.current) return
    const container = host.current
    const { signal, downsample_step } = detail
    const values = [
      signal.samples.map((_, index) => (index * downsample_step) / signal.sample_rate_hz),
      ...signal.channel_map.map((_, channel) => signal.samples.map((sample) => sample[channel])),
    ]
    const chart = new uPlot(
      {
        width: Math.max(250, container.clientWidth),
        height: 280,
        scales: { x: { time: false } },
        cursor: { drag: { x: true, y: false } },
        legend: { show: false },
        axes: [
          {
            stroke: '#525252',
            grid: { stroke: '#e0e0e0' },
            values: (_, ticks) => ticks.map((tick) => `${tick.toFixed(1)}s`),
          },
          { stroke: '#525252', grid: { stroke: '#e0e0e0' }, size: 65 },
        ],
        series: [
          { label: 'Time' },
          ...signal.channel_map.map((channel, index) => ({
            label: `A${channel + 1}`,
            stroke: colors[index],
            width: 1,
          })),
        ],
      },
      values as uPlot.AlignedData,
      container,
    )
    plot.current = chart
    const observer = new ResizeObserver(([entry]) =>
      chart.setSize({ width: Math.max(250, entry.contentRect.width), height: 280 }),
    )
    observer.observe(container)
    return () => {
      observer.disconnect()
      chart.destroy()
      plot.current = null
    }
  }, [detail])
  useEffect(() => {
    visible.forEach((show, index) => plot.current?.setSeries(index + 1, { show }))
  }, [visible])
  return (
    <>
      <div className="recording-channels" aria-label="Visible channels">
        {detail.signal.channel_map.map((channel, index) => (
          <Checkbox
            id={`inspector-channel-${channel}`}
            key={channel}
            labelText={`A${channel + 1}`}
            checked={visible[index]}
            onChange={(_, { checked }) =>
              setVisible((current) =>
                current.map((show, position) => (position === index ? checked : show)),
              )
            }
          />
        ))}
      </div>
      <p className="caption">
        Drag across the signal to zoom. Double-click the graph to reset. The overview is sampled for
        display; original samples are preserved.
      </p>
      <div
        ref={host}
        className="recording-waveform"
        role="img"
        aria-label="Recorded signal with time in seconds"
      />
    </>
  )
}
