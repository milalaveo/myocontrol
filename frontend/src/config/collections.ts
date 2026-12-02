import { ChartEvaluation, Chemistry, MachineLearningModel } from '@carbon/icons-react'
import type { Collection, RegistryFilter } from '../types/cloud'

export const collections = {
  runs: {
    name: 'Experiments',
    path: '/experiments',
    icon: Chemistry,
    description: 'Track experiments executed on your local workstation.',
    title: 'Experiment history',
    sortFields: ['name', 'family', 'condition', 'status', 'execution_location', 'created_at'],
    tableDescription: 'Configuration, execution status and reproducibility details.',
    filters: [
      {
        key: 'status',
        label: 'Experiment status',
        allLabel: 'All statuses',
        description: 'Matches experiments across the entire registry.',
        options: [
          { value: 'queued', label: 'Queued' },
          { value: 'running', label: 'Running' },
          { value: 'succeeded', label: 'Succeeded' },
          { value: 'failed', label: 'Failed' },
          { value: 'interrupted', label: 'Interrupted' },
        ],
      },
    ] satisfies RegistryFilter[],
    empty:
      'Your registered experiments will appear here. Signals uploaded from Electron are listed under Recordings.',
  },
  models: {
    name: 'Models',
    path: '/models',
    icon: MachineLearningModel,
    description: 'Browse published models and their reproducibility metadata.',
    title: 'Published models',
    sortFields: ['name', 'family', 'condition', 'published_at'],
    tableDescription: 'Verified model versions available to your account.',
    filters: [] as RegistryFilter[],
    empty: 'Published model versions will appear here after a run completes.',
  },
  results: {
    name: 'Results',
    path: '/results',
    icon: ChartEvaluation,
    description: 'Review completed evaluations and compare recognition metrics.',
    title: 'Evaluation results',
    sortFields: [
      'name',
      'family',
      'condition',
      'accuracy',
      'macro_f1',
      'rest_false_activation_rate',
    ],
    tableDescription: 'Metrics linked to models and frozen research manifests.',
    filters: [] as RegistryFilter[],
    empty: 'Completed evaluations will appear here with their metrics.',
  },
} satisfies Record<Collection, object>

export const collectionKeys: Collection[] = ['runs', 'models', 'results']
