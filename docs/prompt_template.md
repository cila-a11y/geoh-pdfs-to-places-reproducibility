# Prompt template

The extraction prompt asks the model to identify terrestrial study localities from geoscience article excerpts.

A simplified version used in the revised manuscript is:

> Extract the terrestrial study localities from the article excerpt below.
>
> A study locality is a concrete place-tied toponym on Earth where the reported research was conducted.
> Examples include field areas, rivers, mountains, caves, mines, islands, basins, outcrops, parks, settlements, or named sampling areas.
>
> Exclude author affiliations, publisher locations, institutions, generic background regions, stratigraphic units, taxonomic names, and non-Earth locations unless clearly used as study localities.
>
> Return valid JSON. For each locality, provide the name, a short evidence snippet, and an importance score from 0 to 10.
