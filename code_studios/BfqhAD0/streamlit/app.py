import streamlit as st
import random

st.title('Hello Streamlit!')

# This creates dummy data for the histogram.
df = {
    'Trial A': (0, 0.8),
    'Trial B': (-2, 1),
    'Trial C': (3, 2),
}

# Uncomment the following to read your own dataset
# dataset = dataiku.Dataset("YOUR_DATASET_NAME_HERE")
# df = dataset.get_dataframe()

data = [
    {'Experiment': name, 'Measurement': random.gauss(mean, standard_deviation)}
    for name, (mean, standard_deviation) in df.items()
    for _ in range(1000)
]

st.vega_lite_chart(
    data,
    {
        'mark': {'type': 'bar', 'opacity': 0.3, 'binSpacing': 0},
        'encoding': {
            'x': {'field': 'Measurement', 'type': 'quantitative', 'bin': {'maxbins': 100}},
            'y': {'aggregate': 'count', 'type': 'quantitative', 'stack': None},
            'color': {'field': 'Experiment', 'type': 'nominal'},
        },
    },
    use_container_width=True,
)
