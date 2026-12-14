# shadcn/ui Card

`src/components/ui/card.tsx` adapts Card and CardContent from
https://github.com/shadcn-ui/ui/blob/main/apps/v4/registry/new-york-v4/ui/card.tsx
(inspected 2026-11-07), using local theme classes and a minimal class-name join.

MIT License

Copyright (c) 2023 shadcn

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

# nflverse team metadata

`src/components/teamLogoData.ts` uses `team_abbr` and `team_name` from the
[nflverse teams release](https://github.com/nflverse/nflverse-data/releases/tag/teams).
The CSV was retrieved on 2026-12-14 and matched the
[published SHA-256](https://github.com/nflverse/nflverse-data/releases/expanded_assets/teams)
`4eab559fcf89cb4eaf61cb63a88abc47b01b6c9049187c59f3efe95888c3d048`.
The frontend keeps the 32 current team rows and resolves the app’s `LA` to
the source’s `LAR`. Metadata attribution goes to nflverse under the published
[nflverse license policy](https://github.com/nflverse#licensing) and
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Logo artwork has its own permissions. The release supplies references to
third-party artwork, including ESPN-hosted images. The
[ESPN/Disney terms](https://disneytermsofuse.com/english/) and
[NFL terms](https://www.nfl.com/legal/terms/) did not establish permission
to bundle the referenced files. The frontend displays team names until a
cleared set is available. Add approved PNGs in `src/logos/` using the nflverse
abbreviation as the uppercase filename (for example, `LAR.png`). Record the
artwork source, terms, and any required attribution here before inclusion.
