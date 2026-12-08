"""Name folding for the nonprofit search (NP-5, NP-5b), shared by the model's stored column and
the search code so SQL and Python fold alike: accents folded, punctuation as spaces, characters
past the end of FOLD_TO removed (apostrophes), lower case."""

FOLD_FROM = "ÀÁÂÃÄÅÇÈÉÊËÌÍÎÏÑÒÓÔÕÖÙÚÛÜÝàáâãäåçèéêëìíîïñòóôõöùúûüýÿ-/,.()" + "'’"
FOLD_TO = "AAAAAACEEEEIIIINOOOOOUUUUYaaaaaaceeeeiiiinooooouuuuyy      "
NAME_SQL = (f"lower(translate(coalesce(legal_name, '') || ' ' || coalesce(operating_name, '') || "
            f"' ' || coalesce(alt_names, ''), '{FOLD_FROM.replace(chr(39), chr(39) * 2)}', "
            f"'{FOLD_TO}'))")  # fmt: skip
