# agents/

The instructions of each kind of Claude session the program starts, one file per role, in `roles/`. The program picks the role; the model comes from the site config (`models`), not from these files.

| File | The session |
|---|---|
| `triager.md` | scores a new item and says whether it is a duplicate |
| `shaper.md` | turns an Idea into a ticket that can be checked |
| `builder.md` | makes the change a ticket asks for |
| `researcher.md` | answers a Research ticket |
| `checker.md` | judges a finished change against its ticket |
