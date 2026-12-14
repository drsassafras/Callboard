+++
type = "feature"
summary = "Settings that can't be used in the project are folded away on the Integrations page, by one shared test"
+++

Every setting now says what of the project it works on, and the Integrations page sorts each integration's Settings by that, in one place. A setting the project can't use is folded into one row, "N don't apply here", that names them and opens to set one anyway. One the project's file already sets stays in view, with why it doesn't apply on its row.
In a Python project, Code Validation no longer lists gosec, go vet, RuboCop, luacheck, clang-tidy, ktlint, PMD, Clippy, dotnet format, php -l, perl -cw or swift-format among its settings. The PEP 621 checks need a pyproject.toml, PEP 508 a requirements file and PEP 561 a typed package. Dead and needless code and Strict type inference are pyright's rules alone, so they fold away while pyright is off. Dependencies folds away its package.json, requirements and Dockerfile settings where the project has none of them, Previews its image and Home Assistant settings, and Translations its Python calls in a project with no Python.
A toggle nothing sets now shows the state it really has here: on where the project's language or its own settings turn it on (flake8 where the project keeps flake8's settings), where it used to show off.
The test is policy.unavailable, from each setting's needs (what of the project it reads) and through (the toggles it runs through). The tools' list asks the same test for a tool's toggle, so a tool and its setting can't disagree. A new setting says what it needs where it's made, in its schema or in standards.toml.
